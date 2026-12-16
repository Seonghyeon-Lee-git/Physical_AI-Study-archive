"""
basic_stack_rgb_env.py - Stack 환경 (UR5e)의 카메라 이미지를 색 순서를 바꿔 올바른 색으로 띄운다.

기준 버전   : robosuite 1.5.2, mujoco 3.9.x, opencv-python
실행       : python basic_stack_rgb_env.py
결과       : 빨간 큐브가 빨갛게, 초록 큐브가 초록으로 보인다

준비       : 이 파일과 수업용 stack.py를 같은 폴더(ch04)에 두고, 그 폴더에서 실행
            (robosuite 설치 폴더의 stack.py는 바꾸지 않음 - import stack이 대신 등록)

이전 버전에서 고친곳
    1. load_controller_config('OSC_POSE') → load_composite_controller_config(robot="UR5e")
        (default_ur5e.json : BASIC, 팔 OSC_POSE, 그리퍼 GRIP)
    2. 'gripper0_eef'                     → 'gripper0_right_eef'
    3. macros.IMAGE_CONVENTION = "opencv" → 이미지 위아래가 뒤집히지 않게 (suite.make 전에)
    4. 카메라 위치를 콛에서 지정 (table_arena.xml을 바꾸지 않아도 같은 화면)
    5. 홈 포즈 이동에 최대 스탭 제한, 같은 이미지를 5000번 그리던 반복문 → 한번 그리고 SHOW_MS동안 표시
    6. 자동 종료 (try / finally)
    7. cv2.COLOR_BGR2RGV → cv2.COLOR_RGB2BGR (실제 변환 방향에 맞춘 이름, 결과 이미지는 같음)

사실 확인
    robosuite 카메라 이미지는 RGB 순서다. cv2.imshow는 BGR 순서로 해석하므로
    변환 없이 띄우면 R과 B가 바뀌어 빨강 ↔ 파랑으로 보인다.
    (이전 버전의 "robosuite 기본 형식이 BGR"이라는 설명은 반대)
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

# 로봇 컨트롤러 설정
config = load_composite_controller_config(robot="Panda")

cam_hegiht = 840    # 이미지 크기 설정 (높이)
cam_width = 840     # 이미지 크기 설정 (너비)
act_period = 5      # 행동값 = 1/act_period = 0.2 → 한 스탭 목표 1cm 위로
init_z_pos = 1.2    # 로봇 초기 높이 (단위: meter)
MAX_STEPS = 300     # 홈 포즈 이동 최대 스탭
SHOW_MS = 10000     # 이미지 표시 시간 [ms] (아무 키나 누르면 바로 종료)

# 환경 인스턴스 생성
env = suite.make(
    env_name = "Stack",
    robots = "UR5e",
    controller_configs = config,

    has_renderer = False,           # 화면 창 없음 (cv2.imshow로 확인)
    has_offscreen_renderer = True,  # 카메라 이미지 생성에 필요
    use_camera_obs = True,          # 관측값에 카메라 이미지 포함
    camera_depths = True,           # 깊이 이미지도 함께
    
    camera_names = ["agentview", "birdview"],
    camera_heights = cam_hegiht,
    camera_widths = cam_width,
)
env.reset()


def set_camera_pos(name, pos):
    """카메라 위치를 코드에서 바꾼다 (수업용 table_arena.xm 45 · 47줄과 같은 값)"""
    cam_id = env.sim.model.camera_name2id(name)
    env.sim.model.cam_pos[cam_id] = pos
    env.sim.forward()

set_camera_pos("birdview", [0, 0, 1.5])
set_camera_pos("agentview", [1.2, 0, 2.2])
EEF = env.sim.model.body_name2id("gripper0_right_eef")

ok = False
try:
    # 로봇의 홈 포즈로 이동 (z = 1.2m 근처까지 위로)
    for n in range(MAX_STEPS):
        action = np.array([0, 0, 1/act_period, 0, 0, 0, 0])
        obs, reward, done, info = env.step(action)
        robot_pos = env.sim.data.body_xpos[EEF]
        if abs(robot_pos[2] - init_z_pos) <= 0.05:
            break
        print(f"홈 포즈 : {n + 1} 스탭, 그리퍼 높이 {robot_pos[2]:.3f}m")

        # 이미지 형식 변환 : RGB → BGR (cv2.imshow가 기대하는 순서)
        agentview_img = cv2.cvtCOlor(obs["agentview_image"], cv2.COLOR_RGB2BGR)
        birdview_img = cv2.cvtCOlor(obs["birdview_image"], cv2.COLOR_RGB2BGR)
        cv2.imshow("agentview", agentview_img)
        cv2.imshow("birdview", birdview_img)
        cv2.waitKey(SHOW_MS)    # 창을 실제로 그림
        ok = True
except KeyboardInterrupt:                           # Ctrl+C로 멈춘 경우
    print("\n사용자가 중단했습니다.")
except Exception:
    traceback.print_exc()                           # 그 밖의 오류 : 내용을 보여 준다
finally:                                            # 정상 종료 · 오류 · Ctrl+C 모두 여기를 지남
    env.close()                                     # 시뮬레이션 창 닫기
    print("종료합니다.")                              
    sys.stdout.flush()
    os._exit(0 if ok else 1)      