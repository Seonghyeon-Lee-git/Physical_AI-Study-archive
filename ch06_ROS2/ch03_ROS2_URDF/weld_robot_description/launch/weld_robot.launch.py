import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node

PACKAGE = 'weld_robot_description'
ROBOT = 'weld_robot'


def generate_launch_description():
    share = get_package_share_directory(PACKAGE)
    urdf_file = os.path.join(share,'urdf',ROBOT + '.urdf')
    rviz_file = os.path.join(share, 'rviz', ROBOT + '.rviz')

    with open(urdf_file, 'r') as f:
        robot_description = f.read()
    
    return LaunchDescription([
        Node(
            package='robot_state_publisher',
            executable='robot_state_publisher',
            parameters=[{'robot_description': robot_description}]
        ),
        Node(
            package='joint_state_publisher_gui',
            executable='joint_state_publisher_gui',
            name='joint_state_publisher_gui'
        ),
        Node(
            package='rviz2',
            executable='rviz2',
            arguments=['-d', rviz_file]
        ),
    ])