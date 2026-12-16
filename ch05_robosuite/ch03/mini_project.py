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

macros.IMAGE_CONVENTION = "opencv"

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

EEF = env.sim.model.body_name2id("gripper0_right_eef")
CUBE = env.sim.model.body_name2id("cube_main")
robot_pos_init = env.sim.data.body_xpos[EEF].copy()
#cube_pos = env.sim.data.body_xpos[CUBE].copy()

def show(name, rgb, wait=1):
    """robosuite의 RGB 이미지를 OpenCV 창에 표시"""
    cv2.imshow(name, cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    cv2.waitKey(wait)

TARGET_XY = np.array([0.05, 0.15])  # 내려놓을 위치 [m], 5cm, 15cm
FORCE_LIMIT = 10.0  # [N] 닿음 판정

def detect_cube(obs):
    # Canny -> findContours -> approxPolyDB -> 중심
    # 깊이 + 변환 행렬 -> 월드 좌표
    obs = move_axis(2, INIT_Z, 0.05, -1, True)
    color = obs["birdview_image"].copy()
    gray = cv2.cvtColor(color, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, threshold1=200, threshold2=200)
    contours, _ = cv2.findContours(edges.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    approx = None
    for contour in contours:
        if len(contour) >= 4:
            poly = cv2.approxPolyDP(contour, 0.04 * cv2.arcLength(contour, True), True)
            if len(poly) == 4:
                approx = poly
    if approx is None:
        print("큐브 (꼭짓점 4개 윤곽)를 찾지 못했습니다.")
        return None

    average_with = int(np.mean(approx[:, 0, 0]))    # 꼭짓점 4개의 평균 = 중심
    average_height = int(np.mean(approx[:, 0, 1]))
    print(f"큐브 픽셀 : (height, width) = ({average_height}, {average_with})")
    #show("birdview", color, SHOW_MS)

    depth_img = get_real_depth_map(env.sim, obs["birdview_depth"])
    world_to_cam_matrix = get_camera_transform_matrix(
        sim=env.sim, camera_name="birdview", camera_height=CAM_HEIGHT, camera_width=CAM_WIDTH
    )
    cam_to_world_matrix = np.linalg.inv(world_to_cam_matrix)
    cube_world = transform_from_pixels_to_world(
        pixels=np.array([average_height, average_with]),
        depth_map=depth_img,
        camera_to_world_transform=cam_to_world_matrix,
    )
    real_pos = env.sim.data.body_xpos[CUBE]
    print(f"cube_pos (카메라)   : {np.round(cube_world, 4)}")
    print(f"real_pos (실제)     : {np.round(real_pos, 4)}")
    print(f"차이 [cm]           : {np.round((cube_world - real_pos) * 100, 2)}")
    
    return cube_world       # [x, y, z_윗면]

def ee_force_z():
    return robot.ee_force["right"][2]

def move_axis(axis, target, tol, grip, check_force=False, hold_xy = None):
    # 닿으면 (n, "힘 감지") 반환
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
        fz = ee_force_z()
        if fz > FORCE_LIMIT:
            if check_force:
                return (n, "힘 감지")
        show("agentview", obs["agentview_image"])
    #print(f"{n} 스텝, 목표까지 남은 거리 {abs(dist) * 100:.2f}cm")
    return obs

def hold(grip, steps):      # 팔 정지, 그리퍼만
    obs = None
    for _ in range(steps):
        obs, reward, done, info = env.step(np.array([0, 0, 0, 0, 0, 0, grip]))
        show("agentview", obs["agentview_image"])
    return obs

ok = False
try:
    for trial in range(5):          # 5번 반복
        obs = env.reset()
        robot = env.robots[0]
        cube = detect_cube(obs)     # 찾기
        if cube is None:
            continue
        # 잡기 -> 옮겨 놓기 -> 결과 기록
        move_axis(0, cube[0], 0.001, -1, True)
        move_axis(1, cube[1], 0.001, -1, True)
        move_axis(2, cube[2] - CUBE_HALF, 0.01, -1, True, cube[:2])

        #move_axis(2, cube[2], 0.01, 1, True)
        hold(1, 15)
        move_axis(2, robot_pos_init[2], 0.01, 1, True)
        move_axis(0, TARGET_XY[0], 0.001, 1, True)
        move_axis(1, TARGET_XY[1], 0.001, 1, True)
        steps, status = move_axis(2, 0, 0.01, 1, True, TARGET_XY[:2])
        if status == "힘 감지":
            print(f"{steps}스텝에서 접촉")
            hold(-1, 5)
        move_axis(2, robot_pos_init[2], 0.01, -1, True)
        obs["cube_pos"] = env.sim.data.body_xpos[CUBE].copy()
        err_detect = np.linalg.norm(cube[:2] - obs["cube_pos"][:2])
        err_place = np.linalg.norm(obs["cube_pos"][:2] - TARGET_XY)
        print(f"검출오차 : {err_detect:.2f}")
        print(f"놓은 위치 오차: ({err_place:.2f})")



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