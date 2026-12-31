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
  enum class Phase {
    IDLE,
    HOLD_LINE1,   // 철판 잡고 1번 줄(위쪽) 높이로 이동
    WAIT_LINE1,   // grinder 1번 줄 연마 대기
    HOLD_LINE2,   // 철판 더 들어 올려 2번 줄(아래쪽) 높이로 이동
    WAIT_LINE2,   // grinder 2번 줄 연마 대기
    RETURN        // 원래 지그 자리에 내려놓고 복귀
  };

  void load_motions();
  void on_start(const std_msgs::msg::Empty::SharedPtr msg);
  void on_line1_done(const std_msgs::msg::Empty::SharedPtr msg);
  void on_line2_done(const std_msgs::msg::Empty::SharedPtr msg);
  void execute_next_step();

  rclcpp::Publisher<trajectory_msgs::msg::JointTrajectory>::SharedPtr traj_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr attach_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr detach_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr line1_start_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr line2_start_pub_;
  rclcpp::Publisher<std_msgs::msg::Empty>::SharedPtr done_pub_;

  rclcpp::Subscription<std_msgs::msg::Empty>::SharedPtr start_sub_;
  rclcpp::Subscription<std_msgs::msg::Empty>::SharedPtr line1_done_sub_;
  rclcpp::Subscription<std_msgs::msg::Empty>::SharedPtr line2_done_sub_;

  rclcpp::TimerBase::SharedPtr step_timer_;
  rclcpp::TimerBase::SharedPtr init_detach_timer_;

  std::vector<HandlerStep> hold_line1_steps_;
  std::vector<HandlerStep> hold_line2_steps_;
  std::vector<HandlerStep> return_steps_;
  size_t idx_ = 0;
  Phase phase_ = Phase::IDLE;
};

#endif  // WELDING_DUAL_PROJECT__HANDLER_ROBOT_HPP_