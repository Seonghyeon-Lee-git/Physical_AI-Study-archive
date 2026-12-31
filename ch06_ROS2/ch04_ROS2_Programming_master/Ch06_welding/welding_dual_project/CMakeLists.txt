cmake_minimum_required(VERSION 3.8)
project(welding_dual_project)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

# find dependencies
find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(std_msgs REQUIRED)
find_package(trajectory_msgs REQUIRED)
find_package(tf2_ros REQUIRED)
find_package(ament_index_cpp REQUIRED)
find_package(yaml-cpp REQUIRED)
# uncomment the following section in order to fill in
# further dependencies manually.
# find_package(<dependency> REQUIRED)
include_directories(include)

add_executable(welding_robot src/welding_robot.cpp)
ament_target_dependencies(welding_robot
  rclcpp
  std_msgs
  trajectory_msgs
  tf2_ros
  ament_index_cpp
)
target_link_libraries(welding_robot yaml-cpp)

add_executable(handler_robot src/handler_robot.cpp)
ament_target_dependencies(handler_robot
  rclcpp
  std_msgs
  trajectory_msgs
  ament_index_cpp
)
target_link_libraries(handler_robot yaml-cpp)

add_executable(grinder_robot src/grinder_robot.cpp)
ament_target_dependencies(grinder_robot rclcpp std_msgs trajectory_msgs ament_index_cpp)
target_link_libraries(grinder_robot yaml-cpp)
target_include_directories(grinder_robot PUBLIC include)

install(TARGETS grinder_robot handler_robot welding_robot DESTINATION lib/${PROJECT_NAME})

install(DIRECTORY urdf config launch meshes
  DESTINATION share/${PROJECT_NAME}
)

find_package(controller_interface REQUIRED)
find_package(pluginlib REQUIRED)

# 1) force_controller 플러그인 라이브러리
add_library(force_controller SHARED src/force_controller.cpp)
target_compile_features(force_controller PUBLIC cxx_std_17)
ament_target_dependencies(force_controller
  controller_interface
  pluginlib
  rclcpp
  std_msgs
)
pluginlib_export_plugin_description_file(controller_interface force_controller_plugin.xml)

# 2) 가상 스프링 힘 센서 노드
add_executable(virtual_force_sensor src/virtual_force_sensor.cpp)
ament_target_dependencies(virtual_force_sensor
  rclcpp
  sensor_msgs
  std_msgs
)

install(TARGETS force_controller
  ARCHIVE DESTINATION lib
  LIBRARY DESTINATION lib
  RUNTIME DESTINATION bin
)

install(TARGETS virtual_force_sensor
  DESTINATION lib/${PROJECT_NAME}
)

install(PROGRAMS
  scripts/experiment_dashboard.py
  DESTINATION lib/${PROJECT_NAME}
)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  # the following line skips the linter which checks for copyrights
  # comment the line when a copyright and license is added to all source files
  set(ament_cmake_copyright_FOUND TRUE)
  # the following line skips cpplint (only works in a git repo)
  # comment the line when this package is in a git repo and when
  # a copyright and license is added to all source files
  set(ament_cmake_cpplint_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()
endif()

ament_package()
