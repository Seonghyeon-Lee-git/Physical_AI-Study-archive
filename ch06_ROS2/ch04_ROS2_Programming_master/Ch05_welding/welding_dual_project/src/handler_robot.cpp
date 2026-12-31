#include "welding_dual_project/handler_robot.hpp"

#include <chrono>
#include <functional>

#include "ament_index_cpp/get_package_share_directory.hpp"
#include "trajectory_msgs/msg/joint_trajectory_point.hpp"
#include "yaml-cpp/yaml.h"

using namespace std::chrono_literals;

HandlerRobotNode::HandlerRobotNode() : Node("handler_robot") {
  traj_pub_ = this->create_publisher<trajectory_msgs::msg::JointTrajectory>(
    "/handler/arm_controller/joint_trajectory", 10);
  attach_pub_ = this->create_publisher<std_msgs::msg::Empty>("/handler/attach", 10);
  detach_pub_ = this->create_publisher<std_msgs::msg::Empty>("/handler/detach", 10);
  weld_start_pub_ = this->create_publisher<std_msgs::msg::Empty>("/weld", 10);
  weld_detach_pub_ = this->create_publisher<std_msgs::msg::Empty>("/weld/detach", 10);

  start_sub_ = this->create_subscription<std_msgs::msg::Empty>(
    "/handler/start", 10,
    std::bind(&HandlerRobotNode::on_start, this, std::placeholders::_1));

  weld_done_sub_ = this->create_subscription<std_msgs::msg::Empty>(
    "/weld/done", 10,
    std::bind(&HandlerRobotNode::on_weld_done, this, std::placeholders::_1));

  load_motions();

  // 시뮬레이션 시작 직후 두 DetachableJoint가 붙어 있지 않도록 초기 분리
  init_detach_timer_ = this->create_wall_timer(2s, [this]() {
    init_detach_timer_->cancel();
    detach_pub_->publish(std_msgs::msg::Empty());
    weld_detach_pub_->publish(std_msgs::msg::Empty());
    RCLCPP_INFO(this->get_logger(), "초기화 분리 완료 (/handler/detach, /weld/detach 발행)");
  });

  RCLCPP_INFO(this->get_logger(), "handler_robot 준비됨 (/handler/start 대기)");
}

void HandlerRobotNode::load_motions() {
  std::string pkg_share = ament_index_cpp::get_package_share_directory("welding_dual_project");
  std::string motion_file = pkg_share + "/config/handler_motion.yaml";

  try {
    YAML::Node config = YAML::LoadFile(motion_file);
    place_steps_.clear();
    after_weld_steps_.clear();

    auto parse_section = [&](const std::string & key, std::vector<HandlerStep> & target) {
      if (!config[key]) {
        return;
      }
      for (const auto & item : config[key]) {
        HandlerStep s;
        s.step = item["step"].as<std::string>();
        s.sec = item["sec"].as<double>();
        s.path = item["path"].as<std::vector<double>>();
        if (item["attach"]) s.attach = item["attach"].as<bool>();
        if (item["detach"]) s.detach = item["detach"].as<bool>();
        target.push_back(s);
      }
    };

    parse_section("handler_steps", place_steps_);
    parse_section("after_weld_steps", after_weld_steps_);

    RCLCPP_INFO(this->get_logger(),
      "handler 자세 로드 완료 (배치: %zu개, 용접 후 확인/복귀: %zu개)",
      place_steps_.size(), after_weld_steps_.size());
  } catch (const std::exception & e) {
    RCLCPP_ERROR(this->get_logger(), "handler_motion.yaml 로드 실패: %s", e.what());
  }
}

void HandlerRobotNode::on_start(const std_msgs::msg::Empty::SharedPtr /*msg*/) {
  if (place_steps_.empty()) {
    RCLCPP_WARN(this->get_logger(), "실행할 handler_steps 데이터가 없습니다.");
    return;
  }
  if (phase_ != Phase::IDLE) {
    RCLCPP_WARN(this->get_logger(), "이미 전체 시퀀스가 진행 중입니다.");
    return;
  }

  // 움직이기 직전 두 DetachableJoint를 확실히 분리한 뒤 0.3초 후 출발
  detach_pub_->publish(std_msgs::msg::Empty());
  weld_detach_pub_->publish(std_msgs::msg::Empty());
  RCLCPP_INFO(this->get_logger(), "  -> 시작 전 /handler/detach, /weld/detach 발행 (초기 분리)");

  phase_ = Phase::PLACING;
  idx_ = 0;

  step_timer_ = this->create_timer(300ms, [this]() {
    step_timer_->cancel();
    this->execute_next_step();
  });
}

void HandlerRobotNode::on_weld_done(const std_msgs::msg::Empty::SharedPtr /*msg*/) {
  if (after_weld_steps_.empty()) {
    RCLCPP_WARN(this->get_logger(), "실행할 after_weld_steps 데이터가 없습니다.");
    phase_ = Phase::IDLE;
    return;
  }
  if (phase_ == Phase::PLACING || phase_ == Phase::AFTER_WELD) {
    RCLCPP_WARN(this->get_logger(), "핸들러가 이동 중이어서 /weld/done을 무시합니다.");
    return;
  }

  RCLCPP_INFO(this->get_logger(), "/weld/done 수신 -> 용접 철판 들어 올려 확인 후 복귀 시작!");
  phase_ = Phase::AFTER_WELD;
  idx_ = 0;
  execute_next_step();
}

void HandlerRobotNode::execute_next_step() {
  const auto & steps = (phase_ == Phase::PLACING) ? place_steps_ : after_weld_steps_;

  if (idx_ >= steps.size()) {
    if (phase_ == Phase::PLACING) {
      phase_ = Phase::WAITING_WELD;
      weld_start_pub_->publish(std_msgs::msg::Empty());
      RCLCPP_INFO(this->get_logger(),
        "handler 배치 완료 -> /weld 자동 발행 (용접 완료 /weld/done 대기)");
    } else {
      phase_ = Phase::IDLE;
      RCLCPP_INFO(this->get_logger(),
        "전체 시퀀스 완료! (들어 올려 확인 -> 내려놓기 -> 복귀 끝)");
    }
    return;
  }

  const auto & s = steps[idx_++];

  trajectory_msgs::msg::JointTrajectory traj;
  traj.joint_names = {
    "panda_joint1", "panda_joint2", "panda_joint3",
    "panda_joint4", "panda_joint5", "panda_joint6", "panda_joint7"
  };

  trajectory_msgs::msg::JointTrajectoryPoint pt;
  pt.positions = s.path;
  int32_t sec_part = static_cast<int32_t>(s.sec);
  uint32_t nanosec_part = static_cast<uint32_t>((s.sec - sec_part) * 1e9);
  pt.time_from_start.sec = sec_part;
  pt.time_from_start.nanosec = nanosec_part;
  traj.points.push_back(pt);

  traj_pub_->publish(traj);

  const char * tag = (phase_ == Phase::PLACING) ? "handler 배치" : "handler 확인/복귀";
  RCLCPP_INFO(this->get_logger(), "[%s %zu/%zu] %s (%.1f초)",
    tag, idx_, steps.size(), s.step.c_str(), s.sec);

  auto duration = std::chrono::milliseconds(static_cast<int64_t>(s.sec * 1000.0) + 300);
  step_timer_ = this->create_timer(duration, [this, s]() {
    step_timer_->cancel();

    if (s.attach) {
      attach_pub_->publish(std_msgs::msg::Empty());
      RCLCPP_INFO(this->get_logger(), "  -> /handler/attach 발행");
    }
    if (s.detach) {
      detach_pub_->publish(std_msgs::msg::Empty());
      RCLCPP_INFO(this->get_logger(), "  -> /handler/detach 발행");
    }

    // Gazebo 브리지가 attach/detach를 완전히 처리할 시간(0.3초) 확보 후 다음 이동
    if (s.attach || s.detach) {
      step_timer_ = this->create_timer(300ms, [this]() {
        step_timer_->cancel();
        this->execute_next_step();
      });
    } else {
      this->execute_next_step();
    }
  });
}

int main(int argc, char ** argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<HandlerRobotNode>());
  rclcpp::shutdown();
  return 0;
}