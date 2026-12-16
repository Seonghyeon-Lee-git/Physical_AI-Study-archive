"""
detect_color_cube.py - 버드뷰 이미지에서 HSV 색 범위로 빨간 · 초록 큐브를 찾는다 (stack_solver 클래스)

기준 버전   : robosuite 1.5.2, mujoco 3.9.x, opencv-python
실행       : python detect_color_cube.py
화면       : RGB → HSV → 마스크 → 블러 마스크 → 검출 결과 순서로 SHOW_MS씩 표시 (아무 키나 누르면 다음)
            빨강 5장 → 초록 5장, 끝나면 자동 종료

준비       : 이 파일과 수업용 stack.py를 같은 폴더(ch04)에 두고, 그 폴더에서 실행
            (robosuite 설치 폴더의 stack.py는 바꾸지 않음 - import stack이 대신 등록)

"""
import os
import sys
import traceback

import cv2
import numpy as np
import robosuite as suite
import robosuite.macros as macros
from robosuite import load_composite_controller_config

import stack    # 같은 폴더의 수업용 stack.py로 "Stack" 환경 등록을 덮어씀 (suite.make 전에, 지우지 말 것)
import time
macros.IMAGE_CONVENTION = "opencv"      # 이미지 위쪽 = 실제 위쪽 (suite.make 전에 설정)

SHOW_MS = 5000     # 각 이미지 표시 시간

# HSV 색 범위 (OpenCV : H 0~179, S 0~255, V 0~255)
COLOR_RANGE = {
    "red" : (np.array([0, 100, 100]), np.array([40, 255, 255])),     # 빨간색 범위의 최소값 / 최대값
    "green" : (np.array([40, 50, 50]), np.array([80, 255, 255])),     # 빨간색 범위의 최소값 / 최대값
}

class stack_solver(object):
    def __init__(self, cam_height, cam_width):
        self.cam_height = cam_height        # 이미지 크기 설정 (높이)
        self.cam_width = cam_width          # 이미지 크기 설정 (너비)
        self.act_period = 5                 # 홈 포즈 이동 행동값 = 1/act_period
        self.init_z_pos = 1.2               # 로봇 초기 높이 (단위: meter)

        # 로봇 컨트롤러 설정 (클래스 안에서 만든다)
        config = load_composite_controller_config(robot="UR5e")

        # 환경 인스턴스 생성
        self.env = suite.make(
            env_name = "Stack",
            robots = "UR5e",
            controller_configs = config,

            has_renderer = False,           # 화면 창 없음 (cv2.imshow로 확인)
            has_offscreen_renderer = True,  # 카메라 이미지 생성에 필요
            use_camera_obs = True,          # 관측값에 카메라 이미지 포함
            camera_depths = True,           # 깊이 이미지도 함께
            
            camera_names = ["agentview", "birdview"],
            camera_heights = self.cam_hegiht,
            camera_widths = self.cam_width,
        )
        self.env.reset()
        self.set_camera_pos("birdview", [0, 0, 1.5])
        self.set_camera_pos("agentview", [1.2, 0, 2.2])
        self.eef_id = self.env.sim.model.body_name2id("gripper0_right_eef")


    def set_camera_pos(self,name, pos):
        """카메라 위치를 코드에서 바꾼다 (수업용 table_arena.xm 45 · 47줄과 같은 값)"""
        cam_id = self.env.sim.model.camera_name2id(name)
        self.env.sim.model.cam_pos[cam_id] = pos
        self.env.sim.forward()

    def detect_color_cube(self, rgb_image, color, is_vis):
        # RGB 영상을 HSV 영상으로 변환 (robosuite 이미지는 RGB)
        hsv = cv2.cvtColor(rgb_image, cv2.COLORRGB2HSV)
        frame = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2BGR)  # 그리기 · 표시용 (imshow는 BGR)

        # 색상 범위 내의 영역 찾기 (범위 안 = 흰색 255, 밖 = 검은색 0)
        lower, upper = COLOR_RANGE[color]
        mask = cv2.inRange(hsv, lower, upper)

        # 영역을 블러 처리하여 노이즈 제거
        blurred_mask = cv2.GaussianBlur(mask, (9, 9), 0)

        # 영역 내에서 컨투어(윤곽) 찾기
        contours, _ = cv2.findContours(blurred_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        centers = []
        for contour in contours:
            # 컨투어의 둘레 길이를 계산
            perimeter = cv2.arcLength(contour, True)

            # 컨투어를 근사화하여 다각형으로 표현
            approx = cv2.approxPolyDP(contour, 0.04 * perimeter, True)

            # 다각형이 4개의 꼭지점을 가지면서 면적이 일정 크기 이상인 경우
            if len(approx) == 4 and cv2.contourArea(approx) > 1000:
                cv2.drawContours(frame, [approx], 0, (255, 0, 0), 5)  # 큐브 윤곽 그리기 (BGR -> 파란색)
                centers.append((int(np.mean(approx[:, 0, 1])), int(np.mean(approx[:, 0, 0]))))
        print(f"{color:<5} : 검출 {len(centers)}개, 중심 픽셀 (height, width) = {centers}")

        if is_vis:
            original = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2BGR)
            for title, img in [("RGB", original),             # 원본 영상
                            ("HSV", hsv),                  # HSV 값을 BGR처럼 그린 것 (색이 이상해 보이는 게 정상)
                            ("mask", mask),                # 색상 영역이 마스킹된 영상
                            ("blurred_mask", blurred_mask),# 블러 처리하여 노이즈 제거된 영상
                            ("result", frame)]:            # 감지된 큐브 영상
                print(f"  화면 : {color} {title}")
                cv2.imshow("frame", img)
                cv2.waitKey(SHOW_MS)
        return centers


if __name__ == "__main__":
    ok = False
    solver = None
    try:
        # 클래스 선언
        solver = stack_solver(cam_height=840, cam_width=840)

        # 로봇의 홈 포즈로 이동
        for n in range(300):
            action = np.array([0, 0, 1 / solver.act_period, 0, 0, 0, 0])
            obs, reward, done, info = solver.env.step(action)
            robot_pos = solver.env.sim.data.body_xpos[solver.eef_id]
            if abs(robot_pos[2] - solver.init_z_pos) <= 0.05:
                break

        birdview_rgb = obs["birdview_image"]        # 이미 RGB -> 변환 불필요

        # 빨간색 큐브 검출
        solver.detect_color_cube(rgb_image=birdview_rgb, color="red", is_vis=True)

        # 초록색 큐브 검출
        solver.detect_color_cube(rgb_image=birdview_rgb, color="green", is_vis=True)
        ok = True
    except KeyboardInterrupt:
        print("\n사용자가 중단했습니다.")
    except Exception:                               # 그 밖의 오류 : 내용을 보여 준다
        traceback.print_exc()
    finally:
        cv2.destroyAllWindows()
        if solver is not None:
            solver.env.close()
        print("종료합니다.")
        sys.stdout.flush()
        os._exit(0 if ok else 1)