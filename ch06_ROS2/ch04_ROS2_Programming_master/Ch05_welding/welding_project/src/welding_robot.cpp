#include "welding_project/welding_robot.hpp"

#include <chrono>
#include <cmath>
#include <functional>

#include "ament_index_cpp/get_package_share_directory.hpp"
#include "trajectory_msgs/msg/joint_trajectory_point.hpp"
#include "yaml-cpp/yaml.h"

using namespace std::chrono_literals;

WeldingRobotNode::WeldingRobotNode() : Node("welding_robot") {
  // shift_mm 파라미터 선언 (기본값 0.0 mm)
  this->declare_parameter<double>("shift_mm", 0.0);
  double shift_mm = this->get_parameter("shift_mm").as_double();

  // 철판이 X축(앞)으로 shift_mm 만큼 밀린 위치로 목표 용접선 갱신
  target_x_ = (seam_x_ + shift_mm / 1000.0) - gap_ * std::cos(M_PI / 4.0);

  RCLCPP_INFO(this->get_logger(),
    "철판 오프셋 적용: shift_mm=%.2f mm (목표 x=%.4f, z=%.4f)",
    shift_mm, target_x_, target_z_);   

  // 1. TF 리스너 설정 (world -> tool_tip 확인용)
  tf_buffer_ = std::make_shared<tf2_ros::Buffer>(this->get_clock());
  tf_listener_ = std::make_shared<tf2_ros::TransformListener>(*tf_buffer_);

  // 2. 퍼블리셔 (arm_controller) & 서브스크라이버 (/weld)
  traj_pub_ = this->create_publisher<trajectory_msgs::msg::JointTrajectory>(
    "/arm_controller/joint_trajectory", 10);

  weld_sub_ = this->create_subscription<std_msgs::msg::Empty>(
    "/weld", 10,
    std::bind(&WeldingRobotNode::on_weld_command, this, std::placeholders::_1));

  // 3. config/welding_motion.yaml 로드
  load_motions();

  // 4. 용접 중 오차 측정을 위한 100ms 타이머
  check_timer_ = this->create_wall_timer(
    100ms, std::bind(&WeldingRobotNode::check_tip_error, this));

  // 슬라이드 12번 기준: 준비 완료 로그
  RCLCPP_INFO(this->get_logger(), "준비됨");
}

void WeldingRobotNode::load_motions() {
  std::string pkg_share = ament_index_cpp::get_package_share_directory("welding_project");
  std::string motion_file = pkg_share + "/config/welding_motion.yaml";

  try {
    YAML::Node config = YAML::LoadFile(motion_file);
    motions_.clear();

    // 섹션 이름을 받아서 motions_ 벡터에 순서대로 추가하는 헬퍼 람다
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

    // 1. 용접 위치로 가는 단계 (before)
    size_t before_count = append_section("before");

    // 2. 용접 하는 단계 (weld)
    size_t weld_start_idx = motions_.size();
    size_t weld_count = append_section("weld");

    // total_weld_sec이 있으면 weld 구간 스텝들에만 총 시간을 균등 배분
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

    // 3. 끝나고 복귀해서 손 흔드는 단계 (after)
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
  worst_error_mm_ = 0.0;
  current_step_idx_ = 0;
  execute_next_step();
}

void WeldingRobotNode::execute_next_step() {
  if (current_step_idx_ >= motions_.size()) {
    is_welding_ = false;
    in_weld_segment_ = false;
    if (worst_error_mm_ < 1.0) {
      RCLCPP_INFO(this->get_logger(),
        "성공: 있어야 할 자리에서 벗어난 거리 최대 %.2f mm", worst_error_mm_);
    } else {
      RCLCPP_WARN(this->get_logger(),
        "실패(1mm 초과): 있어야 할 자리에서 벗어난 거리 최대 %.2f mm", worst_error_mm_);
    }
    return;
  }

  const auto & m = motions_[current_step_idx_];
  in_weld_segment_ = (m.step.find("weld") != std::string::npos ||
                      m.step.find("용접") != std::string::npos);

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

  // 해당 단계 시간(sec)이 지나면 현재 tool_tip 좌표를 출력하고 다음 단계 호출
  auto duration = std::chrono::milliseconds(static_cast<int64_t>(m.sec * 1000.0) + 200);
  step_timer_ = this->create_timer(duration, [this, m]() {
    step_timer_->cancel();

    try {
      auto t = tf_buffer_->lookupTransform("world", "tool_tip", tf2::TimePointZero);
      RCLCPP_INFO(this->get_logger(),
        "[측정] %-12s | x=%.4f  y=%.4f  z=%.4f  | 시간=%.1f초",
        m.step.c_str(),
        t.transform.translation.x,
        t.transform.translation.y,
        t.transform.translation.z,
        m.sec);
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
    double actual_x = t.transform.translation.x;
    double actual_z = t.transform.translation.z;

    double dx = actual_x - target_x_;
    double dz = actual_z - target_z_;
    double dist_mm = std::hypot(dx, dz) * 1000.0;

    if (dist_mm > worst_error_mm_) {
      worst_error_mm_ = dist_mm;
      RCLCPP_WARN(this->get_logger(),
        "[오차 갱신] x=%.4f z=%.4f (목표 x=%.4f z=%.4f) -> %.2f mm",
        actual_x, actual_z, target_x_, target_z_, dist_mm);
    }
  } catch (const tf2::TransformException &) {
    // TF가 아직 안 올라온 초기 프레임은 무시
  }
}

int main(int argc, char ** argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<WeldingRobotNode>());
  rclcpp::shutdown();
  return 0;
}