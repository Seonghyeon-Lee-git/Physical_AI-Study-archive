"""
basic_pick_place_env.py - PickPlace 환경(UR5e)을 만들고 agentview · birdview 이미지를 화면에 띄운다.

기준 버전 : robosuite 1.5.2, mujoco 3.9.x, opencv-python
실행     : python basic_pick_place_env.py

"""
import os
import sys
import traceback

import cv2
import numpy as np
import robosuite as suite
import robosuite.macros as macros
from robosuite import load_composite_controller_config

macros.IMAGE_CONVENTION = "opencv"  # suite.make 전에 설정

SHOW_MS = 30000      # 이미지 표시 시간 [ms] (아무 키나 누르면 바로 종료)
BIRDVIEW_POS = [-0.2, 0, 3.0]    # bin1(물체 상자) 바로 위
AGENTVIEW_POS = [1.0, 0, 1.75]   # 로봇 전체가 보이게


class place_solver(object):
    def __init__(self, cam_height, cam_width):
        self.cam_height = cam_height      # 이미지 크기 설정 (높이)
        self.cam_width = cam_width        # 이미지 크기 설정 (너비)
        self.act_period = 5               # 홈 포즈 이동 행동값 = 1/act_period (한 스텝 목표 1 cm)
        self.init_z_pos = 1.2             # 로봇 초기 높이 (단위 : meter)

        config = load_composite_controller_config(robot="UR5e")  # 로봇 컨트롤러 설정 (OSC_POSE)

        # 환경 인스턴스 생성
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
        print(f"홈 포즈 : {n + 1} 스텝, 그리퍼 높이 {robot_pos[2]:.3f} m")

        # 이미지 형식 변환 : RGB -> BGR (cv2.imshow가 기대하는 순서)
        agentview_bgr = cv2.cvtColor(obs["agentview_image"], cv2.COLOR_RGB2BGR)
        birdview_bgr = cv2.cvtColor(obs["birdview_image"], cv2.COLOR_RGB2BGR)
        cv2.imshow("agentview", agentview_bgr)
        cv2.imshow("birdview", birdview_bgr)
        cv2.waitKey(SHOW_MS)
        ok = True
    except KeyboardInterrupt:
        print("\n사용자가 중단했습니다.")
    except Exception:                                     # 그 밖의 오류 : 내용을 보여 준다
        traceback.print_exc()
    finally:
        cv2.destroyAllWindows()
        if solver is not None:
            solver.env.close()
        print("종료합니다.")
        sys.stdout.flush()
        os._exit(0 if ok else 1)