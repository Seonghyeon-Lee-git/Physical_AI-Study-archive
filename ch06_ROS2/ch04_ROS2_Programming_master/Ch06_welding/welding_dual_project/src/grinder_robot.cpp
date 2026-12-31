#include "welding_dual_project/grinder_robot.hpp"

#include <chrono>
#include <functional>
#include <algorithm>

#include "ament_index_cpp/get_package_share_directory.hpp"
#include "trajectory_msgs/msg/joint_trajectory_point.hpp"
#include "yaml-cpp/yaml.h"

using namespace std::chrono_literals;

GrinderRobotNode::GrinderRobotNode() : Node("grinder_robot") {
  traj_pub_ = this->create_publisher<trajectory_msgs::msg::JointTrajectory>(
    "/grinder/arm_controller/joint_trajectory", 10);
  press_pub_ = this->create_publisher<std_msgs::msg::Float64MultiArray>(
    "/grinder/press_position/commands", 10);

  target_force_pub_ = this->create_publisher<std_msgs::msg::Float64>(
  "/grinder/force_controller/target_force", 10);
  grind_state_pub_ = this->create_publisher<std_msgs::msg::Float64MultiArray>(
  "/grinder/grind_state", 10);

  line1_done_pub_ = this->create_publisher<std_msgs::msg::Empty>("/grind/line1_done", 10);
  line2_done_pub_ = this->create_publisher<std_msgs::msg::Empty>("/grind/line2_done", 10);

  line1_start_sub_ = this->create_subscription<std_msgs::msg::Empty>(
    "/grind/line1_start", 10,
    std::bind(&GrinderRobotNode::on_line1_start, this, std::placeholders::_1));

  line2_start_sub_ = this->create_subscription<std_msgs::msg::Empty>(
    "/grind/line2_start", 10,
    std::bind(&GrinderRobotNode::on_line2_start, this, std::placeholders::_1));
  
  mode_sub_ = this->create_subscription<std_msgs::msg::String>(
    "/grinder/control_mode", 10,
    [this](const std_msgs::msg::String::SharedPtr msg) {
      if (msg->data == "force" || msg->data == "position") {
        control_mode_ = msg->data;
        RCLCPP_INFO(this->get_logger(), "제어 모드 변경 -> %s", control_mode_.c_str());
      }
    });

  load_motions();
  RCLCPP_INFO(this->get_logger(), "grinder_robot 준비됨 (/grind/line1_start 대기)");
}

void GrinderRobotNode::load_motions() {
  std::string pkg_share = ament_index_cpp::get_package_share_directory("welding_dual_project");
  std::string motion_file = pkg_share + "/config/grinding_motion.yaml";

  try {
    YAML::Node config = YAML::LoadFile(motion_file);
    line1_steps_.clear();
    line2_steps_.clear();

    auto parse_section = [&](const std::string & key, std::vector<GrinderStep> & target) {
      if (!config[key]) return;
      for (const auto & item : config[key]) {
        GrinderStep s;
        s.step = item["step"].as<std::string>();
        s.sec = item["sec"].as<double>();
        s.path = item["path"].as<std::vector<double>>();
        target.push_back(s);
      }
    };

    parse_section("line1_steps", line1_steps_);
    parse_section("line2_steps", line2_steps_);

    RCLCPP_INFO(this->get_logger(),
      "grinder 자세 로드 완료 (1번줄: %zu개, 2번줄: %zu개)",
      line1_steps_.size(), line2_steps_.size());
  } catch (const std::exception & e) {
    RCLCPP_ERROR(this->get_logger(), "grinding_motion.yaml 로드 실패: %s", e.what());
  }
}

void GrinderRobotNode::send_target_force(double force) {
  std_msgs::msg::Float64 msg;
  msg.data = force;
  target_force_pub_->publish(msg);
}

void GrinderRobotNode::publish_grind_state(int line_id, double progress, bool active) {
  std_msgs::msg::Float64MultiArray msg;
  msg.data = {static_cast<double>(line_id), progress, active ? 1.0 : 0.0};
  grind_state_pub_->publish(msg);
}

void GrinderRobotNode::send_press_position(double pos) {
  std_msgs::msg::Float64MultiArray msg;
  msg.data = {pos};
  press_pub_->publish(msg);
}

void GrinderRobotNode::on_line1_start(const std_msgs::msg::Empty::SharedPtr /*msg*/) {
  if (phase_ != Phase::IDLE) {
    RCLCPP_WARN(this->get_logger(), "이미 연마 동작 중이어서 /grind/line1_start를 무시합니다.");
    return;
  }
  RCLCPP_INFO(this->get_logger(), "/grind/line1_start 수신 -> 1번 줄 연마 시작!");
  if (control_mode_ == "force") {
    send_target_force(0.0);
  } else {
    send_press_position(0.0);
  }
  phase_ = Phase::GRIND_LINE1;
  idx_ = 0;
  execute_next_step();
}

void GrinderRobotNode::on_line2_start(const std_msgs::msg::Empty::SharedPtr /*msg*/) {
  if (phase_ != Phase::IDLE) {
    RCLCPP_WARN(this->get_logger(), "이미 연마 동작 중이어서 /grind/line2_start를 무시합니다.");
    return;
  }
  RCLCPP_INFO(this->get_logger(), "/grind/line2_start 수신 -> 2번 줄 연마 시작!");
  if (control_mode_ == "force") {
    send_target_force(0.0);
  } else {
    send_press_position(0.0);
  }
  phase_ = Phase::GRIND_LINE2;
  idx_ = 0;
  execute_next_step();
}

void GrinderRobotNode::execute_next_step() {
  const auto & steps = (phase_ == Phase::GRIND_LINE1) ? line1_steps_ : line2_steps_;
  const char * tag = (phase_ == Phase::GRIND_LINE1) ? "1번줄" : "2번줄";

  if (idx_ >= steps.size()) {
    if (phase_ == Phase::GRIND_LINE1) {
      phase_ = Phase::IDLE;
      line1_done_pub_->publish(std_msgs::msg::Empty());
      RCLCPP_INFO(this->get_logger(), "1번 줄 완료 -> /grind/line1_done 발행");
    } else {
      phase_ = Phase::IDLE;
      line2_done_pub_->publish(std_msgs::msg::Empty());
      RCLCPP_INFO(this->get_logger(), "2번 줄 완료 -> /grind/line2_done 발행");
    }
    return;
  }

  const auto & s = steps[idx_++];
  int line_id = (phase_ == Phase::GRIND_LINE1) ? 1 : 2;

  if (progress_timer_) {
    progress_timer_->cancel();
  }

  if (s.step.find("_0") != std::string::npos || s.step.find("_1") != std::string::npos) {
    int seg = std::stoi(s.step.substr(s.step.size() - 2));
    if (seg == 1) {
      // 시작점: 비드 처음에 닿아 힘을 올림 (progress = 0.0)
      publish_grind_state(line_id, 0.0, true);
      if (control_mode_ == "force") {
        send_target_force(10.0);
        RCLCPP_INFO(this->get_logger(), "[힘 제어] 시작 (목표 10.0 N)");
      } else {
        send_press_position(0.015);
        RCLCPP_INFO(this->get_logger(), "[위치 제어] 시작 (고정 0.015 m)");
      }
    } else {
      // seg 2~11 이동 중: s.sec 동안 20ms 간격으로 progress를 부드럽게 보간
      double p_start = static_cast<double>(seg - 2) / 10.0;
      double p_end = static_cast<double>(seg - 1) / 10.0;
      auto start_time = this->now();
      double total_sec = std::max(s.sec, 0.05);

      progress_timer_ = this->create_timer(
        20ms, [this, line_id, p_start, p_end, start_time, total_sec]() {
          double elapsed = (this->now() - start_time).seconds();
          double ratio = std::clamp(elapsed / total_sec, 0.0, 1.0);
          double p = p_start + (p_end - p_start) * ratio;
          this->publish_grind_state(line_id, p, true);
          if (ratio >= 1.0 && this->progress_timer_) {
            this->progress_timer_->cancel();
          }
        });
    }
  } else if (s.step == "line1_retreat" || s.step == "line2_retreat") {
    if (control_mode_ == "force") {
      send_target_force(0.0);
    } else {
      send_press_position(0.0);
    }
    publish_grind_state(0, 0.0, false);
    RCLCPP_INFO(this->get_logger(), "연마 종료 (슬라이더 복귀)");
  }
  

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
  RCLCPP_INFO(this->get_logger(), "[grinder %s %zu/%zu] %s (%.1f초)",
    tag, idx_, steps.size(), s.step.c_str(), s.sec);

  // 연마 이동 중에는 300ms 멈춤 없이 연속 이동
  int64_t extra_ms = 300;
  if ((s.step.find("_0") != std::string::npos || s.step.find("_1") != std::string::npos) &&
      s.step.substr(s.step.size() - 2) != "01") {
    extra_ms = 0;
  }

  auto duration = std::chrono::milliseconds(static_cast<int64_t>(s.sec * 1000.0) + extra_ms);
  step_timer_ = this->create_timer(duration, [this]() {
    step_timer_->cancel();
    this->execute_next_step();
  });
}

int main(int argc, char ** argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<GrinderRobotNode>());
  rclcpp::shutdown();
  return 0;
}