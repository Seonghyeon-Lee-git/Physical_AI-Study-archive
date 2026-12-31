#ifndef WELDING_DUAL_PROJECT__WELDING_ROBOT_HPP_
#define WELDING_DUAL_PROJECT__WELDING_ROBOT_HPP_

#include <memory>
#include <string>
#include <vector>

#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/empty.hpp"
#include "tf2_ros/buffer.h"
#include "tf2_ros/transform_listener.h"
#include "trajectory_msgs/msg/joint_trajectory.hpp"

struct MotionStep {
  std::string step;
  double sec;
  std::vector<double> path;
};

class WeldingRobotNode : public rclcpp::Node {
public:
  WeldingRobotNode();

private:
  void load_motions();
  void on_weld_command(const std_msgs::msg::Empty::SharedPtr msg);
  void execute_next_step();
  void check_tip_error();

  // 듀얼 로봇 X축 용접선 기준 (welding.launch.py / welding_motion.yaml과 일치)
  double welder_base_y_ = -0.30;  // spawn_welder -y 오프셋
  double target_y_ = -0.1050;     // steel_plate 중심 y (고정축)
  double target_z_ = 0.5125;      // 용접선 높이 z

  std::shared_ptr<tf2_ros::Buffer> tf_buffer_;
  std::shared_ptr<tf2_ros::TransformListener> tf_listener_;
  rclcpp::Publisher<trajectory_msgs::msg::JointTrajectory>::SharedPtr traj_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr weld_attach_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr weld_done_pub_;
  rclcpp::Subscription<std_msgs::msg::Empty>::SharedPtr weld_sub_;
  rclcpp::TimerBase::SharedPtr check_timer_;
  rclcpp::TimerBase::SharedPtr step_timer_;

  std::vector<MotionStep> motions_;
  size_t current_step_idx_{0};
  bool is_welding_{false};
  bool in_weld_segment_{false};
  double worst_error_mm_{0.0};
};

#endif  // WELDING_DUAL_PROJECT__WELDING_ROBOT_HPP_