#include "rclcpp/rclcpp.hpp"
#include "msg_srv_action_interface_example/msg/arithmetic_argument.hpp"
#include "rcl_interfaces/msg/set_parameters_result.hpp"

class Argument : public rclcpp::Node
{
public:
  using ArithmeticArgument = msg_srv_action_interface_example::msg::ArithmeticArgument;

  explicit Argument(const rclcpp::NodeOptions & node_options = rclcpp::NodeOptions()); // explict는 자동 형 변환에 이 생성자를 쓰지마라
  virtual ~Argument();

private:
  void publish_random_arithmetic_arguments();
  //void update_parameter();

  float min_random_num_;
  float max_random_num_;

  rclcpp::Publisher<ArithmeticArgument>::SharedPtr arithmetic_argument_publisher_;
  rclcpp::TimerBase::SharedPtr timer_;
  rclcpp::Subscription<rcl_interfaces::msg::ParameterEvent>::SharedPtr parameter_event_sub_;
  rclcpp::AsyncParametersClient::SharedPtr parameters_client_;

  // 멤버 변수 (private 영역)
  OnSetParametersCallbackHandle::SharedPtr parameter_callback_handle_;

  // 콜백 함수 선언
  rcl_interfaces::msg::SetParametersResult update_parameter(const std::vector<rclcpp::Parameter> & params);
};
