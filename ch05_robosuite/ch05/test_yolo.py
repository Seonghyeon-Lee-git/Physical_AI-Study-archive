"""
test_yolo.py - 다시 학습한 YOLO 모델로 PickPlace 작업대의 물체를 검출한다.

기준 버전 : robosuite 1.5.2, mujoco 3.9.x, opencv-python, ultralytics 8.x
실행      : python test_yolo.py   (train_yolo.py로 학습을 끝낸 뒤)
결과      : birdview.jpg 저장 -> YOLO 검출 결과 창 (SHOW_MS 동안 표시)
            milk · bread · coke_can · cereal_box 4종이 검출되어야 한다

quick_start_yolo.py와 같고, 모델 경로(WEIGHTS)만 다르다.
"""
import os
import sys
import traceback

import cv2
import numpy as np
import robosuite as suite
import robosuite.macros as macros
from robosuite import load_composite_controller_config
from ultralytics import YOLO

macros.IMAGE_CONVENTION = "opencv"    # suite.make 전에 설정

WEIGHTS = "runs/detect/train/weights/best.pt"   # train_yolo.py가 만든 가중치
CONF = 0.5                                      # 이 신뢰도 이상인 검출만 표시
SHOW_MS = 5000
BIRDVIEW_POS = [0.1, -0.25, 1.5]
AGENTVIEW_POS = [1.1, 0, 2.2]


class place_solver(object):
    def __init__(self, cam_height, cam_width):
        self.cam_height = cam_height
        self.cam_width = cam_width
        self.act_period = 5
        self.init_z_pos = 1.2

        config = load_composite_controller_config(robot="UR5e")
        self.env = suite.make(
            env_name="PickPlace",
            robots="UR5e",
            controller_configs=config,
            has_renderer=False,
            has_offscreen_renderer=True,
            use_camera_obs=True,
            camera_depths=True,
            camera_names=["agentview", "birdview"],
            camera_heights=self.cam_height,
            camera_widths=self.cam_width,
        )
        self.env.reset()
        self.set_camera_pos("birdview", BIRDVIEW_POS)
        self.set_camera_pos("agentview", AGENTVIEW_POS)
        self.eef_id = self.env.sim.model.body_name2id("gripper0_right_eef")

    def set_camera_pos(self, name, pos):
        cam_id = self.env.sim.model.camera_name2id(name)
        self.env.sim.model.cam_pos[cam_id] = pos
        self.env.sim.forward()


if __name__ == "__main__":
    ok = False
    solver = None
    try:
        solver = place_solver(cam_height=840, cam_width=840)
        action_to_home = np.array([0, 0, 1 / solver.act_period, 0, 0, 0, 0])

        # 로봇의 홈 포즈로 이동
        for n in range(300):
            obs, _, _, _ = solver.env.step(action_to_home)
            robot_pos = solver.env.sim.data.body_xpos[solver.eef_id]
            if abs(robot_pos[2] - solver.init_z_pos) <= 0.05:
                break

        # 작업대 이미지 저장 (RGB -> BGR)
        birdview_bgr = cv2.cvtColor(obs["birdview_image"], cv2.COLOR_RGB2BGR)
        cv2.imwrite("birdview.jpg", birdview_bgr)

        # YOLOv8 모델 로드
        model = YOLO(WEIGHTS)

        # 모델 검출 결과 확인
        result = model.predict("birdview.jpg", save=True, conf=CONF)
        for box in result[0].boxes:
            print(f"검출 : {result[0].names[int(box.cls)]:<12} 신뢰도 {float(box.conf):.2f}")
        if len(result[0].boxes) == 0:
            print(f"검출 : 없음 (신뢰도 {CONF} 이상)")
        plots = result[0].plot()            # 박스를 그린 이미지 (BGR)

        cv2.imshow("plot", plots)
        cv2.waitKey(SHOW_MS)
        ok = True
    except KeyboardInterrupt:
        print("\n사용자가 중단했습니다.")
    except Exception:                         # 그 밖의 오류 : 내용을 보여 준다
        traceback.print_exc()
    finally:
        cv2.destroyAllWindows()
        if solver is not None:
            solver.env.close()
        print("종료합니다.")
        sys.stdout.flush()
        os._exit(0 if ok else 1)