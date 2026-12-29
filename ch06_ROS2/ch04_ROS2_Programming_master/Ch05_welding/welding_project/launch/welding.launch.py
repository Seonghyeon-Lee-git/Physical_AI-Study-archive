import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    IncludeLaunchDescription,
    OpaqueFunction,
    SetEnvironmentVariable,  # [추가 1]
    TimerAction,
)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import Command, LaunchConfiguration
from launch_ros.actions import Node


def launch_setup(context, *args, **kwargs):
    pkg_share = get_package_share_directory('welding_project')
    ros_gz_sim_share = get_package_share_directory('ros_gz_sim')

    # [추가 2] Gazebo가 package://welding_project/... 를 찾을 수 있도록 share 상위 경로 등록
    share_dir = os.path.dirname(pkg_share)
    current_gz_path = os.environ.get('GZ_SIM_RESOURCE_PATH', '')
    new_gz_path = f'{current_gz_path}:{share_dir}' if current_gz_path else share_dir
    set_gz_resource_path = SetEnvironmentVariable(
        name='GZ_SIM_RESOURCE_PATH',
        value=new_gz_path,
    )

    robot_xacro = os.path.join(pkg_share, 'urdf', 'welding_robot.urdf.xacro')
    world_xacro = os.path.join(pkg_share, 'urdf', 'welding_world.urdf.xacro')
    factory_xacro = os.path.join(pkg_share, 'urdf', 'factory.urdf.xacro')

    robot_description = {'robot_description': Command(['xacro ', robot_xacro])}

    # shift_mm 런치 인자 읽기 (mm -> m 변환)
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

    # 3. robot_state_publisher
    rsp_node = Node(
        package='robot_state_publisher',
        executable='robot_state_publisher',
        parameters=[robot_description, {'use_sim_time': True}],
        output='screen',
    )

    # 4. Gazebo에 로봇 + 작업장(welding_world) + 공장 소품(factory) 스폰
    spawn_robot = Node(
        package='ros_gz_sim',
        executable='create',
        arguments=['-topic', 'robot_description', '-name', 'welding_robot'],
        output='screen',
    )

    # 작업장 전체를 X축으로 shift_m 만큼 밀어서 스폰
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

    # 5. 컨트롤러 스포너
    joint_state_broadcaster = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['joint_state_broadcaster'],
        output='screen',
    )

    arm_controller = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['arm_controller'],
        output='screen',
    )

    # 6. C++ 용접 제어 노드 (shift_mm 파라미터 추가 전달)
    welding_node = Node(
        package='welding_project',
        executable='welding_robot',
        name='welding_robot',
        parameters=[
            {'use_sim_time': True},
            {'shift_mm': shift_mm},
        ],
        output='screen',
    )

    return [
        set_gz_resource_path,  # [추가 3] 반드시 gz_sim보다 먼저 실행되도록 맨 위에 배치
        gz_sim,
        clock_bridge,
        rsp_node,
        spawn_robot,
        spawn_world,
        spawn_factory,
        TimerAction(period=3.0, actions=[joint_state_broadcaster, arm_controller]),
        TimerAction(period=5.0, actions=[welding_node]),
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