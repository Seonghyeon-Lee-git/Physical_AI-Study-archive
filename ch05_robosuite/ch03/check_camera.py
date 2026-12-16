"""
check_camera.py - robosuite 카메라 센서 이미지를 OpenCV 창으로 본다.

기준 버전   : robosuite 1.5.2, mujoco 3.9.x (3.10 미만)
실행       : python check_camera.py

이전 버전에서 고친 곳
    1. load_controller_config('IK_POSE')    → load_composite_controller_config(robot="Panda")
    2. macros.py 파일을 직접 고치던 것         → 스크립트 안에서 macros.IMAGE_CONVENTION = "opencv"
        (설치된 패키지 파일을 고치지 않아도 됨. 기본값 "opengl"이면 이미지가 위아래로 뒤집힘)
    3. cv2.imshow(obs[...]) 그대로           → RGB를 BGR로 바꿔서 표시
        (robosuite 이미지는 RGB, cv2.imshow는 BGR로 해석 → 빨간 큐브가 파랗게 보였음)
    4. 자동 종료, 창 닫기

camera_names에 "birdview"를 추가하면 위에서 내려다본 이미지도 얻는다 (버드뷰 실습).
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

macros.IMAGE_CONVENTION = "opencv"      # 이미지 위쪽 = 실제 위쪽 (suite.make 전에 설정)

# 옵션
CAMERA_NAMES = ["agentview", "birdview"]    # 볼 카메라 (frontview, sideview도 있음)
CAM_HEIGHT = 840                            # 이미지 높이 [픽셀]
CAM_WIDTH = 840                             # 이미지 너비 [픽셀]
N_STEPS = 300                               # 실행할 스텝 수
END_PAUSE = 2.0                             # 끝난 뒤 화면 유지 [초]

# 컨트롤러 설정 불러오기 : Panda 전용 기본값 (BASIC, 팔 OSC_POSE)
config = load_composite_controller_config(robot="Panda")

# 환경 생성
env = suite.make(
    env_name = "Lift",              # Block Lifting 환경
    robots = "Panda",               # 로봇 종류 (Sawyer, IIWA, Jaco, Kinova3, UR5e ...)
    controller_configs = config,    # robots를 바꾸면 위 config의 robot=도 같이 바꾼다
    has_renderer = False,           # True -> False : env.render() 창은 쓰지 않음
    has_offscreen_renderer = True,  # False -> True : 카메라 이미지를 만들기 위해 필요
    use_camera_obs = True,          # False -> True : obs에 카메라 이미지 포함
    camera_depths = True,           # 깊이 이미지도 포함 (obs["agentview_depth"]) 
    camera_names = CAMERA_NAMES,
    camera_heights = CAM_HEIGHT,
    camera_widths = CAM_WIDTH
)

# 환경 초기화
obs = env.reset()
print({k: v.shape for k, v in obs.items() if k.endswith("_image") or k.endswith("_depth")})


def show(name, rgb):
    """robosuite의 RGB 이미지를 OpenCV 창에 표시"""
    cv2.imshow(name, cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR))

    
ok = False
try:
    for i in range(N_STEPS):
        action = np.random.randn(env.action_dim)    # 무작위 행동
        obs, reward, done, info = env.step(action)
        for cam in CAMERA_NAMES:
            show(cam, obs[f"{cam}_image"])          # env.render() 대신 cv2로 화면 확인
        if cv2.waitKey(1) & 0xFF == ord("q"):       # q 키로 중간 종료
            break
        if done:
            break
    ok = True
    time.sleep(END_PAUSE)
except KeyboardInterrupt:                           # Ctrl+C로 멈춘 경우
    print("\n사용자가 중단했습니다.")
except Exception:
    traceback.print_exc()                           # 그 밖의 오류 : 내용을 보여 준다
finally:                                            # 정상 종료 · 오류 · Ctrl+C 모두 여기를 지남
    env.close()                                     # 시뮬레이션 창 닫기
    print("종료합니다.")                              
    sys.stdout.flush()
    os._exit(0 if ok else 1)                        # 남은 창 스레드까지 정리하고 바로 종료