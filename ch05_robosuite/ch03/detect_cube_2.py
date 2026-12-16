"""
detect_cube_2.py - 버드뷰 이미지에서 OpenCV로 큐브의 픽셀 위치를 찾는다.
흑백 변환(cvtColor) → Canny → findContours → approxPolyDP → 중심 표시

기준 버전   : robosuite 1.5.2, mujoco 3.9.x, opencv-python, h5py
실행       : python detect_cube_2.py

이전 버전에서 고친 곳  (grasp_cube_by_camera.py와 공통)
    - load_controller_config(robot="Panda"), 'gripper0_right_eef'
    - macros.IMAGE_CONVENTION = "opencv" (macros.py 수정 대신), set_camera_pos() (table_arena.xml 수정 대신)
    - RGB ↔ BGR 변환, 고정 행동값 → 남은 거리 / 5cm, 자동 종료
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
from robosuite.utils.camera_utils import (
    get_camera_transform_matrix,
    get_real_depth_map,
    transform_from_pixels_to_world,
)

macros.IMAGE_CONVENTION = "opencv"      # 픽셀 좌표와 카메라 행렬의 방향을 맞춤(suite.make 전에 설정)

# 옵션
CAM_HEIGHT = 840                            # 이미지 높이 [픽셀]
CAM_WIDTH = 840                             # 이미지 너비 [픽셀]
INIT_Z = 1.5                                # 로봇을 올릴 높이 [m] (버드뷰 화면 밖으로)
BIRDVIEW_POS = [0, 0, 1.5]                  # 이전 버전 table_arena.xml 45줄 수정값
AGENTVIEW_POS = [1.2, 0, 2.2]               # 이전 버전 table_arena.xml 47줄 수정값
CUBE_HALF = 0.02                            # 큐브 반 높이 [m] (깊이 z는 윗면 → 이만큼 내려 잡음)
STEP_MAX = 0.05                             # OSC_POSE : 행동 1.0 = 5cm
MAX_STEPS = 500
SHOW_MS = 2000                              # 검출 결과 화면 유지 [ms]
END_PAUSE = 2.0                             # 끝난 뒤 화면 유지 [초]

# 환경 생성
config = load_composite_controller_config(robot="Panda")
env = suite.make(
    env_name = "Lift",              # Block Lifting 환경
    robots = "Panda",               # 로봇 종류 (Sawyer, IIWA, Jaco, Kinova3, UR5e ...)
    controller_configs = config,    # robots를 바꾸면 위 config의 robot=도 같이 바꾼다
    has_renderer = False,           # True -> False : env.render() 창은 쓰지 않음
    has_offscreen_renderer = True,  # False -> True : 카메라 이미지를 만들기 위해 필요
    use_camera_obs = True,          # False -> True : obs에 카메라 이미지 포함
    camera_depths = True,           # 깊이 이미지도 포함 (obs["agentview_depth"]) 
    camera_names = ["agentview", "birdview"],
    camera_heights = CAM_HEIGHT,
    camera_widths = CAM_WIDTH,
    horizon = 3000,
)
obs = env.reset()

EEF = env.sim.model.body_name2id("gripper0_right_eef")  # 그리퍼 끝
CUBE = env.sim.model.body_name2id("cube_main")


def set_camera_pos(name, pos):
    cam_id = env.sim.model.camera_name2id(name)
    env.sim.model.cam_pos[cam_id] = pos
    env.sim.forward()


def show(name, rgb, wait=1):
    """robosuite의 RGB 이미지를 OpenCV 창에 표시"""
    cv2.imshow(name, cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    cv2.waitKey(wait)


def move_axis(axis, target, tol, grip, label, hold_xy=None):
    """axis 방향으로 target까지 이동하며 agentview를 보여준다.
    hold_xy=(x, y)를 주면 z로 내려가는 동안 x·y도 그 위치로 계속 맞춘다
    (긴 거리를 내려가면 그리퍼가 1cm 이상 밀려 집기에 실패하는 것을 막음)"""
    obs = None
    for n in range(MAX_STEPS):
        pos = env.sim.data.body_xpos[EEF]
        dist = target - pos[axis]
        if abs(dist) <= tol:
            break
        action = np.zeros(7)
        action[axis] = np.clip(dist / STEP_MAX, -1, 1)
        if hold_xy is not None:
            action[0] = np.clip((hold_xy[0] - pos[0]) / STEP_MAX, -1, 1)
            action[1] = np.clip((hold_xy[1] - pos[1]) / STEP_MAX, -1, 1)
        action[6] = grip
        obs, reward, done, info = env.step(action)
        show("agentview", obs["agentview_image"])
    print(f"{label:<8}: {n} 스텝, 남은 거리 {abs(dist) * 100:.2f}cm")
    return obs

def hold(grip, steps):
    obs = None
    for _ in range(steps):
        obs, reward, done, info = env.step(np.array([0, 0, 0, 0, 0, 0, grip]))
        show("agentview", obs["agentview_image"])
    return obs

set_camera_pos("birdview", BIRDVIEW_POS)
set_camera_pos("agentview", AGENTVIEW_POS)


ok = False
try:
    # 로봇을 INIT_Z로 올림 (그리퍼 열림)
    obs = move_axis(2, INIT_Z, 0.05, -1, "초기 위치")   # z = 1.5m로

    # 큐브 픽셀 위치 검출
    color = obs["birdview_image"].copy()             # RGB
    gray = cv2.cvtColor(color, cv2.COLOR_RGB2GRAY)   # 흑백
    edges = cv2. Canny(gray, threshold1=200, threshold2=200)    # 가장자리 -> 가장자리만 흰색으로 바꾼 (840,840) 2차원 배열 이미지
    contours, _ = cv2.findContours(edges.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    # contours 찾아낸 모든 물체들의 외곽선 좌표 묶음 리스트
    # _ (hierarchy): 윤곽선들 간의 부모-자식 포함 관계 정보인데, 바깥쪽만 뽑는 RETR_EXTERNAL을 썼기 때문에 쓸 일이 없어 언더바(_)로 버립니다.
    # cv2.RETR_EXTERNAL -> 가장 바깥쪽 외곽선 뽑기 위해 사용
    # cv2.CHAIN_APPROX_SIMPLE -> 사각형의 네 꼭짓점(모서리) 좌표만 압축해서 저장 / 직선 테두리 위의 모든 픽셀 좌표를 일일이 다 저장하면 데이터가 너무 커짐
    # -> 완벽한 수평·수직 직선 일때만 네 꼭짓점을 줌 만약 큐브가 회전해 있으면 테두리가 계단 모양(지그재그)으로 픽셀에 찍히면서, 꼭짓점이 4개가 아니라 15~40개씩 나옴
    approx = None
    for contour in contours:
        if len(contour) >= 4:                       # 점이 4개 이상인 윤곽만
            poly = cv2.approxPolyDP(contour, 0.04 * cv2.arcLength(contour, True), True)
            # cv2.approxPolyDP()는 울퉁불퉁하거나 자잘한 점이 많은 윤곽선(contour)을 깔끔한 다각형(삼각형, 사각형 등)으로 단순화(근사)시켜서 꼭짓점 좌표만 뽑아내는 함수
            # cv2.arcLength(contour, True)는 해당 윤곽선의 전체 테두리 둘레 길이를 픽셀 단위로 잰다. True는 "시작점과 끝점이 이어진 닫힌 도형(폐곡선)이다"라는 뜻
            # 0.04를 곱한 이유는 원래 윤곽선에서 4%(0.04) 이내로 삐져나온 자잘한 굴곡은 무시하고 직선으로 쫙 펴라는 기준값 -> 오차범위 허용
            if len(poly) == 4:                      # 꼭짓점 4개 → 사각형
                approx = poly
                cv2.drawContours(color, [approx], 0, (0, 255, 0), 2) # 사각형 꼭짓점 좌표(approx)들을 선으로 이어서, 원본 이미지(color) 위에 초록색 테두리를 실제로 그려주는 시각화 함수
    if approx is None:
        print("큐브 (꼭짓점 4개 윤곽)를 찾지 못했습니다.")
        raise SystemExit
    """
    approx = [
        [[380, 410]],   # 0번 꼭짓점
        [[382, 465]],   # 1번 꼭짓점
        [[438, 463]],   # 2번 꼭짓점
        [[435, 408]]    # 3번 꼭짓점
    ] 이런 식으로 (4, 1, 2) 3차원 배열이라 approx[:, 0, 0] 이렇게 4 모서리를 선택하면서 거기서 0번째에 0번째 해서 [] 지우고 x값 뽑는거 y값은 맨뒤에 1로 뽑음
    np.mean은 Numpy 라이브러리에서 평균값뽑는것
    """
    average_with = int(np.mean(approx[:, 0, 0]))    # 꼭짓점 4개의 평균 = 중심
    average_height = int(np.mean(approx[:, 0, 1]))
    cv2.circle(color, (average_with, average_height), radius = 5, color = (0, 0, 255), thickness = -1)  # 파란 점 (큐브는 빨간색이라 빨간 점은 안보임)
    print(f"큐브 픽셀 : (height, width) = ({average_height}, {average_with})")
    show("birdview", color, SHOW_MS)
    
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