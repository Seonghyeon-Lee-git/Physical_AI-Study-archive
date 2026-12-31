#include "welding_dual_project/welding_robot.hpp"

#include <chrono>
#include <cmath>
#include <functional>

#include "ament_index_cpp/get_package_share_directory.hpp"
#include "trajectory_msgs/msg/joint_trajectory_point.hpp"
#include "yaml-cpp/yaml.h"

using namespace std::chrono_literals;

WeldingRobotNode::WeldingRobotNode() : Node("welding_robot") {
  this->declare_parameter<double>("shift_mm", 0.0);
  double shift_mm = this->get_parameter("shift_mm").as_double();

  RCLCPP_INFO(this->get_logger(),
    "용접선 기준 설정: shift_mm=%.2f mm (목표 y=%.4f, z=%.4f)",
    shift_mm, target_y_, target_z_);

  // 1. TF 리스너 설정
  tf_buffer_ = std::make_shared<tf2_ros::Buffer>(this->get_clock());
  tf_listener_ = std::make_shared<tf2_ros::TransformListener>(*tf_buffer_);

  // 2. 퍼블리셔 & 서브스크라이버
  traj_pub_ = this->create_publisher<trajectory_msgs::msg::JointTrajectory>(
    "/welder/arm_controller/joint_trajectory", 10);
  weld_attach_pub_ = this->create_publisher<std_msgs::msg::Empty>("/weld/attach", 10);
  weld_done_pub_ = this->create_publisher<std_msgs::msg::Empty>("/weld/done", 10);

  weld_sub_ = this->create_subscription<std_msgs::msg::Empty>(
    "/weld", 10,
    std::bind(&WeldingRobotNode::on_weld_command, this, std::placeholders::_1));

  // 3. config/welding_motion.yaml 로드
  load_motions();

  // 4. 용접 중 오차 측정 타이머
  check_timer_ = this->create_wall_timer(
    100ms, std::bind(&WeldingRobotNode::check_tip_error, this));

  RCLCPP_INFO(this->get_logger(), "준비됨 (/weld 대기)");
}

void WeldingRobotNode::load_motions() {
  std::string pkg_share = ament_index_cpp::get_package_share_directory("welding_dual_project");
  std::string motion_file = pkg_share + "/config/welding_motion.yaml";

  try {
    YAML::Node config = YAML::LoadFile(motion_file);
    motions_.clear();

    auto append_section = [&](const std::string & section_name) {
      if (!config[section_name]) {
        return static_cast<size_t>(0);
      }
      size_t added = 0;
      for (const auto & item : config[section_name]) {
        MotionStep m;
        m.step = item["step"].as<std::string>();
        m.sec = item["sec"].as<double>();
        m.path = item["path"].as<std::vector<double>>();
        motions_.push_back(m);
        added++;
      }
      return added;
    };

    size_t before_count = append_section("before");
    size_t weld_start_idx = motions_.size();
    size_t weld_count = append_section("weld");

    if (weld_count > 0 && config["defaults"] && config["defaults"]["total_weld_sec"]) {
      double total_weld_sec = config["defaults"]["total_weld_sec"].as<double>();
      double per_step_sec = total_weld_sec / static_cast<double>(weld_count);
      for (size_t i = weld_start_idx; i < weld_start_idx + weld_count; ++i) {
        motions_[i].sec = per_step_sec;
      }
      RCLCPP_INFO(this->get_logger(),
        "용접 구간 총 %.1f초 설정 (단계당 %.2f초, %zu개)",
        total_weld_sec, per_step_sec, weld_count);
    }

    size_t after_count = append_section("after");

    RCLCPP_INFO(this->get_logger(),
      "자세 목록 총 %zu개 로드 완료 (before: %zu, weld: %zu, after: %zu)",
      motions_.size(), before_count, weld_count, after_count);
  } catch (const std::exception & e) {
    RCLCPP_ERROR(this->get_logger(), "welding_motion.yaml 로드 실패: %s", e.what());
  }
}

void WeldingRobotNode::on_weld_command(const std_msgs::msg::Empty::SharedPtr /*msg*/) {
  if (motions_.empty()) {
    RCLCPP_WARN(this->get_logger(), "실행할 motions 데이터가 없습니다.");
    return;
  }

  if (is_welding_) {
    RCLCPP_WARN(this->get_logger(), "이미 용접 동작을 수행 중입니다.");
    return;
  }

  is_welding_ = true;
  in_weld_segment_ = false;
  worst_error_mm_ = 0.0;
  current_step_idx_ = 0;
  execute_next_step();
}

void WeldingRobotNode::execute_next_step() {
  if (current_step_idx_ >= motions_.size()) {
    if (in_weld_segment_) {
      weld_attach_pub_->publish(std_msgs::msg::Empty());
      RCLCPP_INFO(this->get_logger(), "  -> /weld/attach 발행 (철판 결합)");
    }
    is_welding_ = false;
    in_weld_segment_ = false;

    if (worst_error_mm_ < 1.0) {
      RCLCPP_INFO(this->get_logger(),
        "성공: 용접선(y, z)에서 벗어난 거리 최대 %.2f mm", worst_error_mm_);
    } else {
      RCLCPP_WARN(this->get_logger(),
        "실패(1mm 초과): 용접선(y, z)에서 벗어난 거리 최대 %.2f mm", worst_error_mm_);
    }

    weld_done_pub_->publish(std_msgs::msg::Empty());
    RCLCPP_INFO(this->get_logger(), "  -> /weld/done 발행 (핸들러 들어올리기 시작)");
    return;
  }

  const auto & m = motions_[current_step_idx_];
  bool next_is_weld = (m.step.find("weld_") != std::string::npos &&
                       m.step != "weld_01");

  // weld 구간이 방금 끝났으면 두 철판을 결합(/weld/attach)
  if (in_weld_segment_ && !next_is_weld) {
    weld_attach_pub_->publish(std_msgs::msg::Empty());
    RCLCPP_INFO(this->get_logger(), "  -> 용접 완료! /weld/attach 발행 (두 철판 결합)");
  }
  in_weld_segment_ = next_is_weld;

  trajectory_msgs::msg::JointTrajectory traj;
  traj.joint_names = {
    "panda_joint1", "panda_joint2", "panda_joint3",
    "panda_joint4", "panda_joint5", "panda_joint6", "panda_joint7"
  };

  trajectory_msgs::msg::JointTrajectoryPoint pt;
  pt.positions = m.path;
  int32_t sec_part = static_cast<int32_t>(m.sec);
  uint32_t nanosec_part = static_cast<uint32_t>((m.sec - sec_part) * 1e9);
  pt.time_from_start.sec = sec_part;
  pt.time_from_start.nanosec = nanosec_part;
  traj.points.push_back(pt);

  traj_pub_->publish(traj);
  RCLCPP_INFO(this->get_logger(), "[단계 %zu/%zu] %s (%.1f초)",
    current_step_idx_ + 1, motions_.size(), m.step.c_str(), m.sec);

  current_step_idx_++;

  auto duration = std::chrono::milliseconds(static_cast<int64_t>(m.sec * 1000.0) + 200);
  step_timer_ = this->create_timer(duration, [this, m]() {
    step_timer_->cancel();

    try {
      auto t = tf_buffer_->lookupTransform("world", "tool_tip", tf2::TimePointZero);
      double world_x = t.transform.translation.x;
      double world_y = t.transform.translation.y + welder_base_y_;
      double world_z = t.transform.translation.z;

      // handler TF가 덮어씌워진 순간(y ≈ -0.7455) 생략
      if (world_y < -0.50) {
        RCLCPP_WARN(this->get_logger(), "[측정 생략] %-12s (handler TF 혼선)", m.step.c_str());
      } else {
        RCLCPP_INFO(this->get_logger(),
          "[측정] %-12s | x=%.4f  y=%.4f  z=%.4f  | 시간=%.1f초",
          m.step.c_str(), world_x, world_y, world_z, m.sec);
      }
    } catch (const tf2::TransformException &) {
      RCLCPP_WARN(this->get_logger(), "[측정 실패] %s TF 없음", m.step.c_str());
    }

    this->execute_next_step();
  });
}

void WeldingRobotNode::check_tip_error() {
  if (!in_weld_segment_) {
    return;
  }

  try {
    auto t = tf_buffer_->lookupTransform("world", "tool_tip", tf2::TimePointZero);
    double actual_y = t.transform.translation.y + welder_base_y_;
    double actual_z = t.transform.translation.z;

    // handler TF가 덮어씌워진 순간(y ≈ -0.7455) 제외
    if (actual_y < -0.50) {
      return;
    }

    double dy = actual_y - target_y_;
    double dz = actual_z - target_z_;
    double dist_mm = std::hypot(dy, dz) * 1000.0;

    if (dist_mm > worst_error_mm_) {
      worst_error_mm_ = dist_mm;
      RCLCPP_WARN(this->get_logger(),
        "[오차 갱신] y=%.4f z=%.4f (목표 y=%.4f z=%.4f) -> %.2f mm",
        actual_y, actual_z, target_y_, target_z_, dist_mm);
    }
  } catch (const tf2::TransformException &) {
  }
}

int main(int argc, char ** argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<WeldingRobotNode>());
  rclcpp::shutdown();
  return 0;
}