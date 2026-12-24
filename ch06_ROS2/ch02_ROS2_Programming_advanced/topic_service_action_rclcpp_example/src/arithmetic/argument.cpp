#include <chrono>
#include <functional>
#include <random>

#include "arithmetic/argument.hpp"
#include "rcutils/cmdline_parser.h"

using namespace std::chrono_literals;

Argument::Argument(const rclcpp::NodeOptions & node_options)
: Node("argument", node_options), min_random_num_(0.0), max_random_num_(0.0)
  // 부모 클래스와 자신의 멤버 변수를 초기화함 
{
  this->declare_parameter("qos_depth", 10);
  int8_t qos_depth = this->get_parameter("qos_depth").get_value<int8_t>();

  this->declare_parameter("min_random_num", 0.0);
  min_random_num_ = this->get_parameter("min_random_num").get_value<float>();

  this->declare_parameter("max_random_num", 9.0);
  max_random_num_ = this->get_parameter("max_random_num").get_value<float>();
  
  //this->update_parameter();

  parameter_callback_handle_ = this->add_on_set_parameters_callback(std::bind(&Argument::update_parameter, this, std::placeholders::_1));

  const auto QOS_RKL10V = rclcpp::QoS(rclcpp::KeepLast(qos_depth)).reliable().durability_volatile();
  arithmetic_argument_publisher_ = this->create_publisher<ArithmeticArgument>("arithmetic_argument", QOS_RKL10V);
  timer_ = this->create_wall_timer(1s, std::bind(&Argument::publish_random_arithmetic_arguments,this));
}

Argument::~Argument(){}

// void Argument::update_parameter()
// {
//   min_random_num_ = this->get_parameter("min_random_num").get_value<float>();
//   max_random_num_ = this->get_parameter("max_random_num").get_value<float>();
// }

rcl_interfaces::msg::SetParametersResult Argument::update_parameter(
  const std::vector<rclcpp::Parameter> & params)
{
  rcl_interfaces::msg::SetParametersResult result;
  result.successful = true;

  for (const auto & param : params) {
    if (param.get_name() == "min_random_num" &&
      param.get_type() == rclcpp::ParameterType::PARAMETER_DOUBLE)
    {
      min_random_num_ = static_cast<float>(param.as_double());
    } else if (param.get_name() == "max_random_num" &&
      param.get_type() == rclcpp::ParameterType::PARAMETER_DOUBLE)
    {
      max_random_num_ = static_cast<float>(param.as_double());
    }
  }
  return result;
}

void Argument::publish_random_arithmetic_arguments()
{
  std::random_device rd;
  std::mt19937 gen(rd());
  std::uniform_real_distribution<float> distribution(min_random_num_, max_random_num_);

  msg_srv_action_interface_example::msg::ArithmeticArgument msg;
  msg.stamp = this->now();
  msg.argument_a = distribution(gen);
  msg.argument_b = distribution(gen);
  arithmetic_argument_publisher_->publish(msg);

  RCLCPP_INFO(this->get_logger(), "Published argument_a %.2f", msg.argument_a);
  RCLCPP_INFO(this->get_logger(), "Published argument_b %.2f", msg.argument_b);
}

void print_help()
{
  printf("For argument node:\n");
  printf("node_name [-h]\n");
  printf("Options:\n");
  printf("\t-h Help           : Print this help function.\n");
}

int main(int argc, char * argv[])
{
  if (rcutils_cli_option_exist(argv, argv + argc, "-h")) {
    print_help();
    return 0;
  }

  rclcpp::init(argc, argv);

  auto argument = std::make_shared<Argument>();

  rclcpp::spin(argument);

  rclcpp::shutdown();

  return 0;
}