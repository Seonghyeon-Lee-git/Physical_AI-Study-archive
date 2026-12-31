#ifndef WELDING_DUAL_PROJECT__GRINDER_ROBOT_HPP_
#define WELDING_DUAL_PROJECT__GRINDER_ROBOT_HPP_

#include <string>
#include <vector>

#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/empty.hpp"
#include "std_msgs/msg/float64_multi_array.hpp"
#include "trajectory_msgs/msg/joint_trajectory.hpp"
#include "std_msgs/msg/float64.hpp"
#include "std_msgs/msg/string.hpp"


struct GrinderStep {
  std::string step;
  double sec;
  std::vector<double> path;
};

class GrinderRobotNode : public rclcpp::Node {
public:
  GrinderRobotNode();

private:
  enum class Phase { IDLE, GRIND_LINE1, GRIND_LINE2 };

  void load_motions();
  void on_line1_start(const std_msgs::msg::Empty::SharedPtr msg);
  void on_line2_start(const std_msgs::msg::Empty::SharedPtr msg);
  void execute_next_step();
  void send_press_position(double pos);

  void send_target_force(double force);
  void publish_grind_state(int line_id, double progress, bool active);

  std::string control_mode_{"force"};  // "force" 또는 "position"
  rclcpp::Subscription<std_msgs::msg::String>::SharedPtr mode_sub_;
  rclcpp::TimerBase::SharedPtr progress_timer_;

  rclcpp::Publisher<std_msgs::msg::Float64>::SharedPtr target_force_pub_;
  rclcpp::Publisher<std_msgs::msg::Float64MultiArray>::SharedPtr grind_state_pub_;

  rclcpp::Publisher<trajectory_msgs::msg::JointTrajectory>::SharedPtr traj_pub_;
  rclcpp::Publisher<std_msgs::msg::Float64MultiArray>::SharedPtr press_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr line1_done_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr line2_done_pub_;

  rclcpp::Subscription<std_msgs::msg::Empty>::SharedPtr line1_start_sub_;
  rclcpp::Subscription<std_msgs::msg::Empty>::SharedPtr line2_start_sub_;

  rclcpp::TimerBase::SharedPtr step_timer_;

  std::vector<GrinderStep> line1_steps_;
  std::vector<GrinderStep> line2_steps_;
  size_t idx_ = 0;
  Phase phase_ = Phase::IDLE;
};

#endif  // WELDING_DUAL_PROJECT__GRINDER_ROBOT_HPP_