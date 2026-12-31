#include "controller_interface/controller_interface.hpp"
#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/float64.hpp"
#include <algorithm>
#include <atomic>

namespace grinder_force_controller
{

class ForceController : public controller_interface::ControllerInterface
{
public:
  controller_interface::InterfaceConfiguration command_interface_configuration() const override
  {
    controller_interface::InterfaceConfiguration cfg;
    cfg.type = controller_interface::interface_configuration_type::INDIVIDUAL;
    cfg.names.push_back(joint_name_ + "/position");
    return cfg;
  }

  controller_interface::InterfaceConfiguration state_interface_configuration() const override
  {
    controller_interface::InterfaceConfiguration cfg;
    cfg.type = controller_interface::interface_configuration_type::INDIVIDUAL;
    cfg.names.push_back(joint_name_ + "/position");
    return cfg;
  }

  controller_interface::CallbackReturn on_init() override
  {
    auto_declare<std::string>("joint_name", "grinder_press_joint");
    auto_declare<double>("target_force", 10.0);   // 목표 힘 10 N
    auto_declare<double>("admittance_gain", 0.002); // K_f (m / (N*s))
    auto_declare<double>("max_stroke", 0.05);
    return controller_interface::CallbackReturn::SUCCESS;
  }

  controller_interface::CallbackReturn on_configure(const rclcpp_lifecycle::State &) override
  {
    joint_name_ = get_node()->get_parameter("joint_name").as_string();
    target_force_.store(get_node()->get_parameter("target_force").as_double());
    k_f_ = get_node()->get_parameter("admittance_gain").as_double();
    max_stroke_ = get_node()->get_parameter("max_stroke").as_double();

    // 현재 측정 힘 구독 (F/T 센서 브릿지 또는 가상 스프링 노드에서 발행)
    force_sub_ = get_node()->create_subscription<std_msgs::msg::Float64>(
      "/grinder/contact_force", 10,
      [this](const std_msgs::msg::Float64::SharedPtr msg) {
        measured_force_.store(msg->data);
      });

    // 실행 중 목표 힘 변경용 토픽 (0.0 넣으면 복귀, 10.0 넣으면 누르기)
    target_sub_ = get_node()->create_subscription<std_msgs::msg::Float64>(
      "/grinder/force_controller/target_force", 10,
      [this](const std_msgs::msg::Float64::SharedPtr msg) {
        target_force_.store(msg->data);
      });

    return controller_interface::CallbackReturn::SUCCESS;
  }

  controller_interface::CallbackReturn on_activate(const rclcpp_lifecycle::State &) override
  {
    auto pos_opt = state_interfaces_[0].get_optional();
    cmd_pos_ = pos_opt.value_or(0.0);
    return controller_interface::CallbackReturn::SUCCESS;
  }

  controller_interface::return_type update(
    const rclcpp::Time &, const rclcpp::Duration & period) override
  {
    const double dt = period.seconds();
    const double f_target = target_force_.load();
    const double f_meas = measured_force_.load();

    if (f_target <= 0.01) {
      // 목표 힘이 0이면 안전하게 0.0으로 후퇴
      cmd_pos_ = std::max(0.0, cmd_pos_ - 0.04 * dt);
    } else {
      // 어드미턴스 제어: 힘이 모자라면 전진, 넘치면 후퇴
      const double f_err = f_target - f_meas;
      cmd_pos_ = std::clamp(cmd_pos_ + k_f_ * f_err * dt, 0.0, max_stroke_);
    }

    (void)command_interfaces_[0].set_value(cmd_pos_);
    return controller_interface::return_type::OK;
  }

private:
  std::string joint_name_;
  double k_f_{0.002};
  double max_stroke_{0.05};
  double cmd_pos_{0.0};
  std::atomic<double> target_force_{0.0};
  std::atomic<double> measured_force_{0.0};

  rclcpp::Subscription<std_msgs::msg::Float64>::SharedPtr force_sub_;
  rclcpp::Subscription<std_msgs::msg::Float64>::SharedPtr target_sub_;
};

}  // namespace grinder_force_controller

#include "pluginlib/class_list_macros.hpp"
PLUGINLIB_EXPORT_CLASS(
  grinder_force_controller::ForceController,
  controller_interface::ControllerInterface)