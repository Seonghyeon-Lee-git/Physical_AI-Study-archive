#ifndef WELDING_PROJECT__WELDING_ROBOT_HPP_
#define WELDING_PROJECT__WELDING_ROBOT_HPP_

#include <cmath>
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

  // 용접선 기준점 + 3mm gap (45도 방향: 0.003 * cos(45°) ≈ 0.00212)
  double seam_x_ = 0.60;
  double seam_z_ = 0.51;
  double gap_ = 0.003;
  double target_x_ = seam_x_ - gap_ * std::cos(M_PI / 4.0);
  double target_z_ = seam_z_ + gap_ * std::sin(M_PI / 4.0);

  std::shared_ptr<tf2_ros::Buffer> tf_buffer_;
  std::shared_ptr<tf2_ros::TransformListener> tf_listener_;
  rclcpp::Publisher<trajectory_msgs::msg::JointTrajectory>::SharedPtr traj_pub_;
  rclcpp::Subscription<std_msgs::msg::Empty>::SharedPtr weld_sub_;
  rclcpp::TimerBase::SharedPtr check_timer_;
  rclcpp::TimerBase::SharedPtr step_timer_;

  std::vector<MotionStep> motions_;
  size_t current_step_idx_{0};
  bool is_welding_{false};
  bool in_weld_segment_{false};
  double worst_error_mm_{0.0};
};

#endif  // WELDING_PROJECT__WELDING_ROBOT_HPP_