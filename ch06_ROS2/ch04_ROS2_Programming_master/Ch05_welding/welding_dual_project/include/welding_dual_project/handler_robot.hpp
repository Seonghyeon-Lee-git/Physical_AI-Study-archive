#ifndef WELDING_DUAL_PROJECT__HANDLER_ROBOT_HPP_
#define WELDING_DUAL_PROJECT__HANDLER_ROBOT_HPP_

#include <string>
#include <vector>

#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/empty.hpp"
#include "trajectory_msgs/msg/joint_trajectory.hpp"

struct HandlerStep {
  std::string step;
  double sec;
  std::vector<double> path;
  bool attach = false;
  bool detach = false;
};

class HandlerRobotNode : public rclcpp::Node {
public:
  HandlerRobotNode();

private:
  enum class Phase { IDLE, PLACING, WAITING_WELD, AFTER_WELD };

  void load_motions();
  void on_start(const std_msgs::msg::Empty::SharedPtr msg);
  void on_weld_done(const std_msgs::msg::Empty::SharedPtr msg);
  void execute_next_step();

  rclcpp::Publisher<trajectory_msgs::msg::JointTrajectory>::SharedPtr traj_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr attach_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr detach_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr weld_start_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr weld_detach_pub_;

  rclcpp::Subscription<std_msgs::msg::Empty>::SharedPtr start_sub_;
  rclcpp::Subscription<std_msgs::msg::Empty>::SharedPtr weld_done_sub_;

  rclcpp::TimerBase::SharedPtr step_timer_;
  rclcpp::TimerBase::SharedPtr init_detach_timer_;

  std::vector<HandlerStep> place_steps_;
  std::vector<HandlerStep> after_weld_steps_;
  size_t idx_ = 0;
  Phase phase_ = Phase::IDLE;
};

#endif  // WELDING_DUAL_PROJECT__HANDLER_ROBOT_HPP_