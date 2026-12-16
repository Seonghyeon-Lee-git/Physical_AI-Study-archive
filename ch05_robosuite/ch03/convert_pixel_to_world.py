"""
convert_pixel_to_world.py - 검출한 큐브 픽셀 좌표를 월드 좌표로 바꾸고 실제 위치와 비교한다.
get_camera_transform_matrix → np.linalg.inv → transform_from_pixels_to_world
※ 깊이 이미지는 큐브 윗면까지의 거리 → z는 큐브 중심보다 약 2cm 높게 나온다

기준 버전   : robosuite 1.5.2, mujoco 3.9.x, opencv-python, h5py
실행       : python convert_pixel_to_world.py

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
    edges = cv2. Canny(gray, threshold1=200, threshold2=200)    # 가장자리
    contours, _ = cv2.findContours(edges.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    approx = None
    for contour in contours:
        if len(contour) >= 4:                       # 점이 4개 이상인 윤곽만
            poly = cv2.approxPolyDP(contour, 0.04 * cv2.arcLength(contour, True), True)
            if len(poly) == 4:                      # 꼭짓점 4개 → 사각형
                approx = poly
                cv2.drawContours(color, [approx], 0, (0, 255, 0), 2)
    if approx is None:
        print("큐브 (꼭짓점 4개 윤곽)를 찾지 못했습니다.")
        raise SystemExit

    average_with = int(np.mean(approx[:, 0, 0]))    # 꼭짓점 4개의 평균 = 중심
    average_height = int(np.mean(approx[:, 0, 1]))
    cv2.circle(color, (average_with, average_height), radius = 5, color = (0, 0, 255), thickness = -1)  # 파란 점 (큐브는 빨간색이라 빨간 점은 안보임)
    print(f"큐브 픽셀 : (height, width) = ({average_height}, {average_with})")
    show("birdview", color, SHOW_MS)

    # 픽셀 → 월드 좌표
    depth_img = get_real_depth_map(env.sim, obs["birdview_depth"])      # 실제 거리 [m] -> obs["birdview_depth"] 이건 0~1사이로 압축된 가짜 깊이 값이 들어있어서 get_real_depth_map 이걸 통해 실제 거리 얻음
    world_to_cam_matrix = get_camera_transform_matrix(
        sim=env.sim, camera_name="birdview", camera_height=CAM_HEIGHT, camera_width=CAM_WIDTH
    )
    # get_camera_transform_matrix(): 3D 로봇 세계의 한 점 (X, Y, Z)가 카메라 모니터의 몇 번째 픽셀 (u, v)에 찍히는지를 단 한 번의 행렬 곱셈으로 계산해 주는 4×4 변환 행렬을 만들어 주는 함수
    # 2단계 좌표 변화가 일어남 -> 우리가 지금한 이 함수는 월드(3D) → 픽셀(2D)임
    # 1. 카메라가 어디에, 어디를 보고 있나? sim=env.sim, camera_name="birdview"
    #    sim=env.sim과 camera_name="birdview"를 통해 MuJoCo 시뮬레이터에서 birdview 카메라의 설치 위치(cam_xpos)와 바라보는 회전 각도(cam_xmat)를 읽어옵니다.
    #    로봇 기준의 월드 좌표계(World Frame)를 카메라 렌즈를 원점 (0, 0, 0)으로 하는 카메라 좌표계(Camera Frame)로 옮겨줌
    #    예) 로봇 발밑 기준 (0.1, 0.2, 0.8)에 있는 큐브는, 천장 카메라 렌즈에서 정면으로 1.2m 아래에 있다.
    # 2. 렌즈 화각과 해상도가 어떻게 되나? camera_height=CAM_HEIGHT, camera_width=CAM_WIDTH
    #    카메라의 시야각(FOV, Field of View)과 우리가 넘겨준 해상도 camera_height=CAM_HEIGHT, camera_width=CAM_WIDTH를 사용해 계산합니다.
    #    3D 공간에 떠 있는 점을 2D 픽셀 격자(840 × 840) 위로 투영(Projection)
    #    만약 CAM_WIDTH를 840에서 420으로 절반만 줄여 넣으면, 같은 물체라도 찍히는 픽셀 번호가 절반으로 줄어들기 때문에 현재 이미지 해상도를 정확히 알려주어야 함
    cam_to_world_matrix = np.linalg.inv(world_to_cam_matrix)            # 역행렬
    # 앞에서 월드 좌표를 픽셀 좌표로 바꿨는데 이걸 다시 역행렬을 통해 픽셀 좌표를 월드 좌표로 바꿔줘야 우리가 원하는 픽셀 좌표의 월드 좌표를 알수가있음
    # world_to_cam_matrix: "3D 월드 공간의 어느 지점이 2D 카메라 화면의 몇 번 픽셀에 찍히는지" 대응 규칙(공식) 만든것
    # cam_to_world_matrix (역행렬): 그 규칙의 방향을 거꾸로 뒤집어서 "몇 번 픽셀이 3D 월드 공간의 어느 지점인지" 역추적할 수 있는 공식 만든것
    cube_pos = transform_from_pixels_to_world(
        pixels=np.array([average_height, average_with]),
        depth_map=depth_img,
        camera_to_world_transform=cam_to_world_matrix,
    )
    # 우리가 카메라로 관찰한 큐브 윗면의 중앙을 픽셀로 넣고 카메라와 떨어진 실제 길이와 픽셀 좌표를 월드 좌표로 바꾸는 행렬을 통해서 실제 위치를 구하는 역할
    real_pos = env.sim.data.body_xpos[CUBE]
    print(f"cube_pos (카메라)   : {np.round(cube_pos, 4)}")
    print(f"real_pos (실제)     : {np.round(real_pos, 4)}")
    print(f"차이 [cm]           : {np.round((cube_pos - real_pos) * 100, 2)}")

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