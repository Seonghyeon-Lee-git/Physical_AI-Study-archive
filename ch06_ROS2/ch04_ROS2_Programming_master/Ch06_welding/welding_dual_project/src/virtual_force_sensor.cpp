#include <algorithm>
#include <array>
#include <cmath>
#include <string>

#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/joint_state.hpp"
#include "std_msgs/msg/float64.hpp"
#include "std_msgs/msg/float64_multi_array.hpp"

class VirtualForceSensor : public rclcpp::Node {
public:
  VirtualForceSensor() : Node("virtual_force_sensor") {
    joint_sub_ = this->create_subscription<sensor_msgs::msg::JointState>(
      "/grinder/joint_states", 10,
      [this](const sensor_msgs::msg::JointState::SharedPtr msg) {
        for (size_t i = 0; i < msg->name.size(); ++i) {
          if (msg->name[i] == "grinder_press_joint" && i < msg->position.size()) {
            press_pos_ = msg->position[i];
            break;
          }
        }
      });

    // grinder_robot이 발행하는 작업 상태: [line_id(0/1/2), progress(0.0~1.0), active(0/1)]
    state_sub_ = this->create_subscription<std_msgs::msg::Float64MultiArray>(
      "/grinder/grind_state", 10,
      [this](const std_msgs::msg::Float64MultiArray::SharedPtr msg) {
        if (msg->data.size() >= 3) {
          line_id_ = static_cast<int>(msg->data[0]);
          progress_ = std::clamp(msg->data[1], 0.0, 1.0);
          active_ = (msg->data[2] > 0.5);
        }
      });

    force_pub_ = this->create_publisher<std_msgs::msg::Float64>("/grinder/contact_force", 10);

    // 100 Hz로 접촉력 계산 및 발행
    timer_ = this->create_wall_timer(
      std::chrono::milliseconds(10),
      std::bind(&VirtualForceSensor::publish_force, this));

    RCLCPP_INFO(this->get_logger(), "virtual_force_sensor 시작됨 (k=%.0f N/m)", k_spring_);
  }

private:
  // 각 줄 24개 토막의 비드 높이 편차 (m): +면 높음(더 가까이 튀어나옴), -면 낮음
  // press_position을 0.015m로 고정했을 때 1.0~14.4 N 범위로 요동치도록 설계
  static constexpr std::array<double, 24> line1_profile_ = {
     0.0021,  0.0021,  0.0012,  0.0000, -0.0015, -0.0020,
    -0.0022, -0.0032, -0.0040, -0.0025, -0.0005,  0.0012,
     0.0018,  0.0014,  0.0008,  0.0001,  0.0000, -0.0003,
    -0.0015, -0.0028, -0.0038, -0.0042, -0.0030, -0.0015
  };

  static constexpr std::array<double, 24> line2_profile_ = {
    -0.0030, -0.0030, -0.0036, -0.0041, -0.0028, -0.0006,
     0.0010,  0.0014,  0.0012,  0.0004, -0.0004, -0.0005,
    -0.0006, -0.0010, -0.0022, -0.0036, -0.0046, -0.0042,
    -0.0025, -0.0008,  0.0000,  0.0001, -0.0001,  0.0000
  };

  double sample_bead_height(int line, double progress) const {
    const auto & prof = (line == 2) ? line2_profile_ : line1_profile_;
    double f_idx = std::clamp(progress, 0.0, 1.0) * static_cast<double>(prof.size() - 1);
    size_t i0 = static_cast<size_t>(std::floor(f_idx));
    size_t i1 = std::min(i0 + 1, prof.size() - 1);
    double frac = f_idx - static_cast<double>(i0);
    return prof[i0] * (1.0 - frac) + prof[i1] * frac;
  }

  void publish_force() {
    double force = 0.0;
    if (active_ && (line_id_ == 1 || line_id_ == 2)) {
      // 비드가 높을수록(+) 볼과 표면 사이 간격(gap)이 좁아짐
      const double bead_dh = sample_bead_height(line_id_, progress_);
      const double gap = base_gap_ - bead_dh;
      const double penetration = press_pos_ - gap;
      if (penetration > 0.0) {
        force = k_spring_ * penetration;
      }
    }

    std_msgs::msg::Float64 msg;
    msg.data = force;
    force_pub_->publish(msg);
  }

  double base_gap_{0.010};   // 기준 간격 10 mm
  double k_spring_{2000.0};  // 스프링 상수 2000 N/m (1 mm당 2 N)
  double press_pos_{0.0};
  int line_id_{0};
  double progress_{0.0};
  bool active_{false};

  rclcpp::Subscription<sensor_msgs::msg::JointState>::SharedPtr joint_sub_;
  rclcpp::Subscription<std_msgs::msg::Float64MultiArray>::SharedPtr state_sub_;
  rclcpp::Publisher<std_msgs::msg::Float64>::SharedPtr force_pub_;
  rclcpp::TimerBase::SharedPtr timer_;
};

int main(int argc, char ** argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<VirtualForceSensor>());
  rclcpp::shutdown();
  return 0;
}