import json
import os
import subprocess
import sys
import time
import traceback

import cv2
import numpy as np
import robosuite as suite
import robosuite.macros as macros
from robosuite import load_composite_controller_config
from robosuite.utils.camera_utils import (
    get_camera_transform_matrix,
    get_real_depth_map,
    transform_from_pixels_to_world,
)

macros.IMAGE_CONVENTION = "opencv"    # 픽셀 좌표와 카메라 행렬 방향을 맞춤 (suite.make 전에)

ROBOT = "Panda"             # "UR5e"로 바꾸면 이전버전 로봇 (집기가 거의 실패함)
WEIGHTS = "runs/detect/train/weights/best.pt"
CONF = 0.5
TARGET_CLASS = 1            # custom.yaml : 1 = bread
TARGET_OBJ = "Bread"        # robosuite 물체 이름 (목표 자리 VisualBread)
GRASP_DEPTH = 0.02          # 빵 윗면에서 2 cm 아래를 잡음
SAFE_Z = 1.05               # 상자 벽(0.9 m)을 넘어 수평 이동할 높이
PLACE_ABOVE = 0.10          # 목표 자리보다 10 cm 위에서 놓음 (이전버전과 같음)
STEP_MAX = 0.05             # OSC_POSE : 행동 1.0 = 5 cm
MAX_STEPS = 500
SHOW_MS = 3000
END_PAUSE = 2.0
BIRDVIEW_POS = [0.1, -0.25, 1.5]
AGENTVIEW_POS = [1.1, 0, 2.2]

# 별도 프로세스에서 실행할 YOLO 검출 코드 : 박스 목록을 JSON으로 출력하고, 박스를 그린 그림을 저장
DETECT_CODE = r"""
import sys, json, cv2
from ultralytics import YOLO
weights, image, conf, out = sys.argv[1:5]
result = YOLO(weights).predict(image, save=True, conf=float(conf), verbose=False)[0]
cv2.imwrite(out, result.plot())
print(json.dumps({"boxes": result.boxes.data.cpu().numpy().tolist(), "names": result.names}))
"""


def detect_with_yolo(image_path, plot_path="yolo_result.jpg"):
    """YOLO 검출을 별도 파이썬 프로세스로 실행 -> (boxes, names)
    boxes 한 줄 = [x1, y1, x2, y2, 신뢰도, 클래스], names = {클래스 번호: 이름}"""
    run = subprocess.run([sys.executable, "-c", DETECT_CODE, WEIGHTS, image_path, str(CONF), plot_path],
                         capture_output=True, text=True)
    if run.returncode != 0:
        raise RuntimeError("YOLO 검출 실패 :\n" + run.stderr[-2000:])
    data = json.loads(run.stdout.strip().splitlines()[-1])
    boxes = np.array(data["boxes"], dtype=float).reshape(-1, 6)
    names = {int(k): v for k, v in data["names"].items()}
    return boxes, names


class place_solver(object):
    def __init__(self, cam_height, cam_width):
        self.cam_height = cam_height        # 이미지 크기 설정 (높이)
        self.cam_width = cam_width          # 이미지 크기 설정 (너비)
        self.init_z_pos = 1.2               # 로봇 초기 높이 (단위 : meter)

        config = load_composite_controller_config(robot=ROBOT)

        # 환경 인스턴스 생성
        self.env = suite.make(
            env_name="PickPlace",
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
        self.set_camera_pos("birdview", BIRDVIEW_POS)
        self.set_camera_pos("agentview", AGENTVIEW_POS)
        self.eef_id = self.env.sim.model.body_name2id("gripper0_right_eef")

    def set_camera_pos(self, name, pos):
        cam_id = self.env.sim.model.camera_name2id(name)
        self.env.sim.model.cam_pos[cam_id] = pos
        self.env.sim.forward()

    def robot_pos(self):
        return self.env.sim.data.body_xpos[self.eef_id].copy()

    def convert_pixel_to_world(self, depth_img, pixel_pos):
        """픽셀 좌표 (height, width) + 깊이 -> 월드 좌표 [x, y, z]"""
        real_depth_img = get_real_depth_map(self.env.sim, depth_img)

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
        """coord_idx(0 = x, 1 = y, 2 = z) 방향으로 target_obj_pos까지 이동 (매 스텝 남은 거리로 행동값 계산)"""
        for n in range(MAX_STEPS):
            pos = self.robot_pos()
            dist = target_obj_pos[coord_idx] - pos[coord_idx]
            if abs(dist) <= tol:
                break
            action = np.zeros(7)
            action[coord_idx] = np.clip(dist / STEP_MAX, -1, 1)
            if hold_xy is not None:                          # 내려가는 동안 x · y 유지
                action[0] = np.clip((hold_xy[0] - pos[0]) / STEP_MAX, -1, 1)
                action[1] = np.clip((hold_xy[1] - pos[1]) / STEP_MAX, -1, 1)
            action[6] = grip                                # -1 열기, 1 닫기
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
        solver = place_solver(cam_height=840, cam_width=840)
        env = solver.env

        # ①로봇의 홈 포즈로 이동 (그리퍼 열림)
        print("①홈 포즈")
        solver.move_to_target([0, 0, solver.init_z_pos], 2, grip=-1, tol=0.05)

        # 목표 위치 : bin2 안의 빵 자리(VisualBread) 10 cm 위
        tmp_goal_pos = env.sim.data.body_xpos[env.sim.model.body_name2id(f"Visual{TARGET_OBJ}_main")]
        goal_pos = np.array([tmp_goal_pos[0], tmp_goal_pos[1], tmp_goal_pos[2] + PLACE_ABOVE])

        # ②작업대 이미지 저장 -> YOLO 검출
        birdview_bgr = cv2.cvtColor(solver.obs["birdview_image"], cv2.COLOR_RGB2BGR)
        cv2.imwrite("birdview.jpg", birdview_bgr)
        boxes, names = detect_with_yolo("birdview.jpg")     # 별도 프로세스에서 YOLO 실행
        print(f"②검출 {len(boxes)}개 : {[names[int(b[5])] for b in boxes]}")
        cv2.imshow("yolo_results", cv2.imread("yolo_result.jpg"))
        cv2.waitKey(SHOW_MS)
        cv2.destroyWindow("yolo_results")

        # ③빵(클래스 1)의 박스 중심 픽셀 - 여러 개면 신뢰도가 가장 높은 것
        targets = [b for b in boxes if int(b[5]) == TARGET_CLASS]
        if not targets:
            print("빵을 찾지 못했습니다.")
            raise SystemExit
        min_x, min_y, max_x, max_y, conf, cls = max(targets, key=lambda b: b[4])
        center_x = min_x + (max_x - min_x) / 2
        center_y = min_y + (max_y - min_y) / 2
        center_pixel = np.array([center_y, center_x])       # (height, width) 순서
        print(f"③빵 박스 중심 픽셀 (h, w) = ({center_y:.0f}, {center_x:.0f}), 신뢰도 {conf:.2f}")

        # ④픽셀 좌표 -> 월드 좌표 (z = 빵 윗면)
        obj_world_pos = solver.convert_pixel_to_world(depth_img=solver.obs["birdview_depth"], pixel_pos=center_pixel)
        real = env.sim.data.body_xpos[env.sim.model.body_name2id(f"{TARGET_OBJ}_main")]
        print(f"④카메라 {np.round(obj_world_pos, 3)} / 실제 중심 {np.round(real, 3)}")
        grasp_z = obj_world_pos[2] - GRASP_DEPTH

        # ⑤빵으로 이동 -> 잡기 -> 들기
        print("⑤빵으로 이동")
        solver.move_to_target(obj_world_pos, 0, grip=-1, tol=0.002)
        solver.move_to_target(obj_world_pos, 1, grip=-1, tol=0.002)
        solver.move_to_target([0, 0, grasp_z], 2, grip=-1, tol=0.005, hold_xy=obj_world_pos[:2])
        solver.gripper(1, 100)                              # 물체 파지
        solver.move_to_target([0, 0, SAFE_Z], 2, grip=1, tol=0.01)      # 위로 올라가기

        # ⑥목표 위치로 이동 -> 놓기
        print("⑥목표 위치로 이동")
        solver.move_to_target(goal_pos, 0, grip=1, tol=0.005)
        solver.move_to_target(goal_pos, 1, grip=1, tol=0.005)
        solver.move_to_target(goal_pos, 2, grip=1, tol=0.01, hold_xy=goal_pos[:2])
        solver.gripper(-1, 50)                              # 그리퍼 오픈

        # ⑦홈 위치로 이동
        print("⑦홈 복귀")
        solver.move_to_target([0, 0, solver.init_z_pos], 2, grip=-1, tol=0.05)

        env._check_success()                                # objects_in_bins 갱신
        idx = [o.name for o in env.objects].index(TARGET_OBJ)
        placed = bool(env.objects_in_bins[idx])
        print(f"빵 위치 {np.round(env.sim.data.body_xpos[env.sim.model.body_name2id(f'{TARGET_OBJ}_main')], 3)}, "
              f"목표 자리 {np.round(tmp_goal_pos, 3)}")
        print(f"빵이 목표 칸에 들어갔나 : {placed}")
        ok = placed
        time.sleep(END_PAUSE)
    except (KeyboardInterrupt, SystemExit):
        print("\n중단했습니다.")
    except Exception:                                       # 그 밖의 오류 : 내용을 보여 준다
        traceback.print_exc()
    finally:
        cv2.destroyAllWindows()
        if solver is not None:
            solver.env.close()
        print("종료합니다.")
        sys.stdout.flush()
        os._exit(0 if ok else 1)