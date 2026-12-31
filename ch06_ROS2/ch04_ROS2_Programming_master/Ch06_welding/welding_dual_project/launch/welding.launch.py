import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    IncludeLaunchDescription,
    OpaqueFunction,
    SetEnvironmentVariable,
    TimerAction,
)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import Command, LaunchConfiguration
from launch_ros.actions import Node


def launch_setup(context, *args, **kwargs):
    pkg_share = get_package_share_directory('welding_dual_project')
    ros_gz_sim_share = get_package_share_directory('ros_gz_sim')

    share_dir = os.path.dirname(pkg_share)
    current_gz_path = os.environ.get('GZ_SIM_RESOURCE_PATH', '')
    new_gz_path = f'{current_gz_path}:{share_dir}' if current_gz_path else share_dir
    set_gz_resource_path = SetEnvironmentVariable(
        name='GZ_SIM_RESOURCE_PATH',
        value=new_gz_path,
    )

    grinder_xacro = os.path.join(pkg_share, 'urdf', 'grinder_robot.urdf.xacro')
    handler_xacro = os.path.join(pkg_share, 'urdf', 'handler_robot.urdf.xacro')
    world_xacro = os.path.join(pkg_share, 'urdf', 'welding_world.urdf.xacro')
    factory_xacro = os.path.join(pkg_share, 'urdf', 'factory.urdf.xacro')

    grinder_desc = {'robot_description': Command(['xacro ', grinder_xacro])}
    handler_desc = {'robot_description': Command(['xacro ', handler_xacro])}

    shift_mm = float(LaunchConfiguration('shift_mm').perform(context))
    shift_m = shift_mm / 1000.0

    # 1. Gazebo Sim 실행
    gz_sim = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(ros_gz_sim_share, 'launch', 'gz_sim.launch.py')
        ),
        launch_arguments={'gz_args': '-r empty.sdf'}.items(),
    )

    # 2. /clock 브리지
    clock_bridge = Node(
        package='ros_gz_bridge',
        executable='parameter_bridge',
        arguments=['/clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock'],
        output='screen',
    )

    # 3. robot_state_publisher (grinder / handler 분리)
    grinder_rsp = Node(
        package='robot_state_publisher',
        executable='robot_state_publisher',
        namespace='grinder',
        parameters=[grinder_desc, {'use_sim_time': True}],
        output='screen',
    )

    handler_rsp = Node(
        package='robot_state_publisher',
        executable='robot_state_publisher',
        namespace='handler',
        parameters=[handler_desc, {'use_sim_time': True}],
        output='screen',
    )

    # 4. Gazebo에 두 로봇 스폰
    spawn_grinder = Node(
        package='ros_gz_sim',
        executable='create',
        arguments=[
            '-topic', '/grinder/robot_description',
            '-name', 'grinder_robot',
            '-x', '0.0', '-y', '-0.30', '-z', '0.0',
        ],
        output='screen',
    )

    spawn_handler = Node(
        package='ros_gz_sim',
        executable='create',
        arguments=[
            '-topic', '/handler/robot_description',
            '-name', 'handler_robot',
            '-x', '0.0', '-y', '0.35', '-z', '0.0',
        ],
        output='screen',
    )

    # 작업장 & 공장 소품 스폰
    spawn_world = Node(
        package='ros_gz_sim',
        executable='create',
        arguments=[
            '-string', Command(['xacro ', world_xacro]),
            '-name', 'welding_world',
            '-x', str(shift_m),
        ],
        output='screen',
    )

    spawn_factory = Node(
        package='ros_gz_sim',
        executable='create',
        arguments=['-string', Command(['xacro ', factory_xacro]), '-name', 'factory'],
        output='screen',
    )

    # 5. 컨트롤러 스포너 (네임스페이스별 controller_manager 지정)
    grinder_jsb = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['joint_state_broadcaster', '-c', '/grinder/controller_manager'],
        output='screen',
    )
    grinder_arm = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['arm_controller', '-c', '/grinder/controller_manager'],
        output='screen',
    )

    handler_jsb = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['joint_state_broadcaster', '-c', '/handler/controller_manager'],
        output='screen',
    )
    handler_arm = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['arm_controller', '-c', '/handler/controller_manager'],
        output='screen',
    )

    grinder_node = Node(
        package='welding_dual_project',
        executable='grinder_robot',
        name='grinder_robot',
        namespace='grinder',
        parameters=[{'use_sim_time': True}],
        output='screen',
    )

    handler_node = Node(
        package='welding_dual_project',
        executable='handler_robot',
        name='handler_robot',
        namespace='handler',
        parameters=[{'use_sim_time': True}],
        output='screen',
    )

    plate_xacro = os.path.join(pkg_share, 'urdf', 'vertical_plate.urdf.xacro')

    # 독립 모델: 수직 철판 스폰 (테이블 높이 0.50 + 철판 절반 높이 0.10 = 0.60)
    spawn_plate = Node(
        package='ros_gz_sim',
        executable='create',
        arguments=[
            '-string', Command(['xacro ', plate_xacro]),
            '-name', 'vertical_plate',
            '-x', '0.60', '-y', '0.35', '-z', '0.60',
        ],
        output='screen',
    )

    # ROS 2 <-> Gazebo 흡착 attach/detach 브리지
    attach_bridge = Node(
        package='ros_gz_bridge',
        executable='parameter_bridge',
        arguments=[
            '/handler/attach@std_msgs/msg/Empty]gz.msgs.Empty',
            '/handler/detach@std_msgs/msg/Empty]gz.msgs.Empty',
            '/weld/attach@std_msgs/msg/Empty]gz.msgs.Empty',
            '/weld/detach@std_msgs/msg/Empty]gz.msgs.Empty',
        ],
        output='screen',
    )

    # press_position은 일단 비활성(--inactive) 상태로 로드
    grinder_press_pos_spawner = Node(
        package="controller_manager",
        executable="spawner",
        arguments=["press_position", "-c", "/grinder/controller_manager", "--inactive"],
        output="screen",
    )

    # force_controller를 활성 상태로 로드
    grinder_force_spawner = Node(
        package="controller_manager",
        executable="spawner",
        arguments=["force_controller", "-c", "/grinder/controller_manager"],
        output="screen",
    )

    # 가상 스프링 힘 센서 노드
    virtual_force_node = Node(
        package="welding_dual_project",
        executable="virtual_force_sensor",
        output="screen",
    )

    return [
        set_gz_resource_path,
        gz_sim,
        clock_bridge,
        grinder_rsp,
        handler_rsp,
        spawn_grinder,
        spawn_handler,
        spawn_world,
        TimerAction(period=1.5, actions=[spawn_factory, spawn_plate]),
        attach_bridge,
        TimerAction(
            period=4.0,
            actions=[
                grinder_jsb,
                grinder_arm,
                grinder_press_pos_spawner,  # --inactive 로 로드
                grinder_force_spawner,      # active 로 로드
                handler_jsb,
                handler_arm,
            ],
        ),
        TimerAction(
            period=6.0,
            actions=[handler_node, grinder_node, virtual_force_node],
        ),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            'shift_mm',
            default_value='0.0',
            description='작업장(철판)을 X축으로 밀어놓을 거리 (mm)',
        ),
        OpaqueFunction(function=launch_setup),
    ])