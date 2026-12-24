#include <functional>
#include <memory>

#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/string.hpp"

using std::placeholders::_1;  // std::bind로 함수를 묶을 때 "이 자리의 값은 나중에 채운다" 라고 빈자리를 표시하는데 쓰는 이름 모음, std::bind와 함께 쓸 때만 의미가 있음.

class HelloworldSubscriber : public rclcpp::Node
{
public:
  HelloworldSubscriber()
  : Node("Helloworld_subscriber")
  {
    auto qos_profile = rclcpp::QoS(rclcpp::KeepLast(10));
    helloworld_subscriber_ = this->create_subscription<std_msgs::msg::String>("helloworld", qos_profile, 
    std::bind(&HelloworldSubscriber::subscribe_topic_message, this, _1));  // 메시지가 오면 Ros2가 bind결과(msg)로 부르고, 그때 _1자리에 msg가 들어감.
    // std::bind()의 리턴값이 바로 msg를 넣으면 this->subscriber_topic_message(msg)를 실행하는 것임.
  }

private:
  void subscribe_topic_message(const std_msgs::msg::String::SharedPtr msg) const
  {
    RCLCPP_INFO(this->get_logger(), "Received message: '%s'", msg->data.c_str());
  }
  rclcpp::Subscription<std_msgs::msg::String>::SharedPtr helloworld_subscriber_;
};

int main(int argc, char * argv[])
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<HelloworldSubscriber>();
  rclcpp::spin(node);  // helloworld에 메시지가 도착하면, 실행기가 메시지를 꺼내 함수 객체(msg) 호출, 여기서 msg가 _1에 들어감
  rclcpp::shutdown();
  return 0;
}