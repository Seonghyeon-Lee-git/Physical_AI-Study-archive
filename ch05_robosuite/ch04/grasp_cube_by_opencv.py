"""
grasp_cube_by_opencv.py - 버드뷰 이미지로 빨간 · 초록 큐브를 찾아, 빨간 큐브를 집어 초록 큐브 위에 쌓는다.

기준 버전 : robosuite 1.5.2, mujoco 3.5.x, opencv-python
실행      : python grasp_cube_by_opencv.py

흐름
  ① 홈 포즈(z = 1.2 m)로 이동
  ② find_cube_pixel_pose   : HSV 색 범위 + 윤곽 + 꼭짓점 4개 → 중심 픽셀
  ③ convert_pixel_to_world : 깊이 이미지 + 카메라 행렬 → 월드 좌표
  ④ move_to_target         : 빨간 큐브로 x → y → z 이동, 잡기, 들기
  ⑤ 초록 큐브 위로 x → y → z 이동, 놓기, 위로 복귀, 성공 여부 출력

준비      : 이 파일과 수업용 stack.py를 같은 폴더(ch04)에 두고, 그 폴더에서 실행
            (robosuite 설치 폴더의 stack.py는 바꾸지 않음 - import stack이 대신 등록)

"""
import os
import sys
import time
import traceback

import cv2
import numpy as np
import robosuite as suite
import robosuite.macros as macros
from robosuite import load_composite_controller_config

import stack  # 같은 폴더의 수업용 stack.py로 "Stack" 환경 등록을 덮어씀 (suite.make 전에, 지우지 말 것)
from robosuite.utils.camera_utils import (
    get_camera_transform_matrix,
    get_real_depth_map,
    transform_from_pixels_to_world,
)

macros.IMAGE_CONVENTION = "opencv"  # 픽셀 좌표와 카메라 행렬 방향을 맞춤 (suite.make 전에)

SHOW_MS = 10000         # 검출 결과 표시 시간 [ms] (아무 키나 누르면 다음)
STEP_MAX = 0.05         # OSC_POSE : 행동 1.0 = 5 cm
MAX_STEPS = 500         # 이동 한 번의 최대 스텝
PLACE_MARGIN = 0.01     # 초록 큐브 윗면보다 1 cm 높은 곳에서 놓음
END_PAUSE = 2.0
ROBOT = "Panda"         # "UR5e"로 바꾸면 이전버전 로봇 (잡기가 거의 실패함)

COLOR_RANGE = {
    "red":   (np.array([0, 100, 100]), np.array([40, 255, 255])),
    "green": (np.array([40, 50, 50]),   np.array([80, 255, 255])),
}


class stack_solver(object):
    def __init__(self, cam_height, cam_width):
        self.cam_height = cam_height        # 이미지 크기 설정 (높이)
        self.cam_width = cam_width          # 이미지 크기 설정 (너비)
        self.init_z_pos = 1.2               # 로봇 초기 높이 (단위 : meter)

        config = load_composite_controller_config(robot=ROBOT)  # 로봇 컨트롤러 설정

        # 환경 인스턴스 생성
        self.env = suite.make(
            env_name="Stack",
            robots=ROBOT,
            controller_configs=config,

            has_renderer=False,
            has_offscreen_renderer=True,
            use_camera_obs=True,
            camera_depths=True,

            camera_names=["agentview", "birdview"],
            camera_heights=self.cam_height,
            camera_widths=self.cam_width,
            horizon=3000,
        )
        self.obs = self.env.reset()
        self.set_camera_pos("birdview", [0, 0, 1.5])    # 수업용 table_arena.xml 45줄과 같은 값
        self.set_camera_pos("agentview", [1.2, 0, 2.2]) # 수업용 table_arena.xml 47줄과 같은 값
        self.eef_id = self.env.sim.model.body_name2id("gripper0_right_eef")

    def set_camera_pos(self, name, pos):
        cam_id = self.env.sim.model.camera_name2id(name)
        self.env.sim.model.cam_pos[cam_id] = pos
        self.env.sim.forward()

    def robot_pos(self):
        return self.env.sim.data.body_xpos[self.eef_id].copy()

    def find_cube_pixel_pose(self, rgb_image, color, is_vis):
        """특정 색 큐브의 중심 픽셀 (height, width)를 돌려준다. 못 찾으면 None"""
        hsv = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2HSV)        # RGB → HSV
        frame = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2BGR)      # 표시용 복사본

        lower, upper = COLOR_RANGE[color]
        mask = cv2.inRange(hsv, lower, upper)                   # 색상 범위 내의 영역
        blurred_mask = cv2.GaussianBlur(mask, (9, 9), 0)        # 노이즈 제거
        contours, _ = cv2.findContours(blurred_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        center_pixel = None
        for contour in contours:
            perimeter = cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, 0.04 * perimeter, True)
            if len(approx) == 4 and cv2.contourArea(approx) > 1000:
                # 중앙 좌표 계산 (꼭짓점 4개의 평균)
                average_width = int(np.mean(approx[:, 0, 0]))
                average_height = int(np.mean(approx[:, 0, 1]))
                center_pixel = np.array([average_height, average_width])
                # 중앙 좌표 표기 (BGR (255, 0, 0) = 파란 점)
                cv2.circle(frame, (average_width, average_height), radius=5, color=(255, 0, 0), thickness=-1)

        if is_vis:
            cv2.imshow("frame", frame)
            cv2.waitKey(SHOW_MS)
        return center_pixel

    def convert_pixel_to_world(self, depth_img, pixel_pos):
        """픽셀 좌표 (height, width) + 깊이 → 월드 좌표 [x, y, z]"""
        real_depth_img = get_real_depth_map(self.env.sim, depth_img)  # 실제 거리 [m]

        # 좌표계 변환 매트릭스 계산
        world_to_cam_matrix = get_camera_transform_matrix(
            sim=self.env.sim, camera_name="birdview",
            camera_height=self.cam_height, camera_width=self.cam_width,
        )
        cam_to_world_matrix = np.linalg.inv(world_to_cam_matrix)

        # 픽셀 좌표를 월드 좌표로 변환
        world_pos = transform_from_pixels_to_world(
            pixels=pixel_pos, depth_map=real_depth_img, camera_to_world_transform=cam_to_world_matrix,
        )
        return world_pos

    def show_agentview(self):
        cv2.imshow("agentview", cv2.cvtColor(self.obs["agentview_image"], cv2.COLOR_RGB2BGR))
        cv2.waitKey(1)

    def move_to_target(self, target_obj_pos, coord_idx, grip, tol=0.005, hold_xy=None):
        """coord_idx(0 = x, 1 = y, 2 = z) 방향으로 target_obj_pos까지 이동한다.
        매 스텝 남은 거리를 다시 재서 행동값을 정한다 (남은 거리 / 5 cm, -1 ~ 1)."""
        for n in range(MAX_STEPS):
            pos = self.robot_pos()
            dist = target_obj_pos[coord_idx] - pos[coord_idx]
            if abs(dist) <= tol:
                break
            action = np.zeros(7)
            action[coord_idx] = np.clip(dist / STEP_MAX, -1, 1)
            if hold_xy is not None:                      # 내려가는 동안 x · y 유지
                action[0] = np.clip((hold_xy[0] - pos[0]) / STEP_MAX, -1, 1)
                action[1] = np.clip((hold_xy[1] - pos[1]) / STEP_MAX, -1, 1)
            action[6] = grip                            # -1 열기, 1 닫기
            self.obs, _, _, _ = self.env.step(action)
            self.show_agentview()
            print(f"  {'xyz'[coord_idx]} 이동 : {n} 스텝, 남은 거리 {abs(dist) * 100:.2f} cm")

    def gripper(self, grip, steps):
        """팔은 그대로 두고 그리퍼만 움직인다 (1 닫기 / -1 열기)"""
        for _ in range(steps):
            self.obs, _, _, _ = self.env.step(np.array([0, 0, 0, 0, 0, 0, grip]))
            self.show_agentview()


if __name__ == "__main__":
    ok = False
    solver = None
    try:
        # 클래스 선언
        solver = stack_solver(cam_height=840, cam_width=840)
        env = solver.env

        # ① 로봇의 홈 포즈로 이동 (그리퍼 열림)
        print("① 홈 포즈")
        solver.move_to_target([0, 0, solver.init_z_pos], 2, grip=-1, tol=0.05)

        # ② 큐브의 픽셀 좌표 계산
        birdview_rgb = solver.obs["birdview_image"]
        red_cube_pix_pos = solver.find_cube_pixel_pose(rgb_image=birdview_rgb, color="red", is_vis=True)
        green_cube_pix_pos = solver.find_cube_pixel_pose(rgb_image=birdview_rgb, color="green", is_vis=True)
        print(f"② red_cube_pix_pos : {red_cube_pix_pos}, green_cube_pix_pos : {green_cube_pix_pos}")
        if red_cube_pix_pos is None or green_cube_pix_pos is None:
            print("큐브를 찾지 못했습니다.")
            raise SystemExit()

        # ③ 큐브의 픽셀 좌표를 월드 좌표로 변환 (z = 큐브 윗면)
        red_cube_world_pos = solver.convert_pixel_to_world(solver.obs["birdview_depth"], red_cube_pix_pos)
        green_cube_world_pos = solver.convert_pixel_to_world(solver.obs["birdview_depth"], green_cube_pix_pos)
        red_real = env.sim.data.body_xpos[env.cubeA_body_id]
        green_real = env.sim.data.body_xpos[env.cubeB_body_id]
        print(f"③ red   카메라 {np.round(red_cube_world_pos, 4)} / 실제 중심 {np.round(red_real, 4)}")
        print(f"   green 카메라 {np.round(green_cube_world_pos, 4)} / 실제 중심 {np.round(green_real, 4)}")

        # 큐브 크기 (BoxObject.size = 반 길이 [x, y, z])
        red_half = env.cubeA.size[2]        # 0.02 → 빨간 큐브 높이 4 cm
        grasp_z = red_cube_world_pos[2] - red_half                      # 윗면 → 중심
        place_z = green_cube_world_pos[2] + red_half + PLACE_MARGIN     # 초록 윗면 + 빨간 반 높이 + 1 cm

        # ④ 빨간 큐브로 이동 → 잡기 → 들기
        print("④ 빨간 큐브로 이동")
        solver.move_to_target(red_cube_world_pos, 0, grip=-1, tol=0.002)
        solver.move_to_target(red_cube_world_pos, 1, grip=-1, tol=0.002)
        solver.move_to_target([0, 0, grasp_z], 2, grip=-1, tol=0.005, hold_xy=red_cube_world_pos[:2])
        solver.gripper(1, 100)                                          # 큐브 파지
        solver.move_to_target([0, 0, place_z + 0.10], 2, grip=1, tol=0.01)  # 위로 올라가기

        # ⑤ 초록 큐브 위로 이동 → 놓기 → 위로 복귀
        print("⑤ 초록 큐브 위로 이동")
        solver.move_to_target(green_cube_world_pos, 0, grip=1, tol=0.002)
        solver.move_to_target(green_cube_world_pos, 1, grip=1, tol=0.002)
        solver.move_to_target([0, 0, place_z], 2, grip=1, tol=0.005, hold_xy=green_cube_world_pos[:2])
        solver.gripper(-1, 50)                                          # 블록 쌓기 (놓기)
        solver.move_to_target([0, 0, place_z + 0.10], 2, grip=-1, tol=0.01) # 위로 올라가기

        red_now = env.sim.data.body_xpos[env.cubeA_body_id]
        success = bool(env._check_success())  # 빨강이 초록에 닿아 있고, 들려 있고, 잡고 있지 않음
        print(f"빨간 큐브 위치 {np.round(red_now, 3)}, 초록 큐브 위치 {np.round(green_real, 3)}")
        print(f"성공 : {success}")
        ok = success
        time.sleep(END_PAUSE)
    except (KeyboardInterrupt, SystemExit):
        print("\n중단했습니다.")
    except Exception:                               # 그 밖의 오류 : 내용을 보여 준다
        traceback.print_exc()
    finally:
        cv2.destroyAllWindows()
        if solver is not None:
            solver.env.close()
        print("종료합니다.")
        sys.stdout.flush()
        os._exit(0 if ok else 1)