"""
standard_env.py - Lift 환경에 Panda를 만들고 무작위 동작을 실행한다.

기준 버전   : robosuite 1.5.2, mujoco 3.9.x (3.10 미만)
설치       : pip install robosuite "mujoco<3.10"
실행       : python standard_env.py

"""
import os
import sys
import time
import traceback

import numpy as np
import robosuite as suite
from robosuite import load_composite_controller_config

# 컨트롤러 설정 불러오기 : Panda 전용 기본값 (BASIC, 팔 OSC_POSE)
config = load_composite_controller_config(robot="Panda")

# 환경 생성
env = suite.make(
    env_name = "Lift",              # Block Lifting 환경
    robots = "Panda",               # 로봇 종류 (Sawyer, IIWA, Jaco, Kinova3, UR5e ...)
    controller_configs = config,    # robots를 바꾸면 위 config의 robot=도 같이 바꾼다
    has_renderer = True,            # 화면 표시 (WSL2에서는 WSLg 창)
    has_offscreen_renderer = False,
    use_camera_obs = False,
)

# 환경 초기화
env.reset()

EEF = env.sim.model.body_name2id("gripper0_right_eef")  # 그리퍼 끝
CUBE = env.sim.model.body_name2id("cube_main")
CUBE2 = env.sim.model.body_name2id("cube2_main")
CUBE3 = env.sim.model.body_name2id("cube3_main")

robot_pos = env.sim.data.body_xpos[EEF].copy()  # 로봇 말단 위치 [x,y,z]
robot_pos_init = robot_pos                      # 처음 위치 (큐브를 잡은 뒤 원래 높이로 들어 올릴 목표)
cube_pos = env.sim.data.body_xpos[CUBE].copy()  # 큐브 위치
cube2_pos = env.sim.data.body_xpos[CUBE2].copy()
cube3_pos = env.sim.data.body_xpos[CUBE3].copy()  

print(f"robot_pos: {robot_pos}")
print(f"cube_pos: {cube_pos}")
print(f"cube2_pos: {cube2_pos}")

move_x = cube_pos[0] - robot_pos[0]
move_y = cube_pos[1] - robot_pos[1]
move_z = cube_pos[2] - robot_pos[2]

print(f"move_x: {move_x}")
print(f"move_y: {move_y}")
print(f"move_z: {move_z}")

# 한 축씩 이동하는 함수 
# action = [x, y, z, 회전(축-각) 3개, 그리퍼]   그리퍼 -1 열림 / 1 닫힘
STEP_MAX = 0.1 # OSC_POSE output_max : 행동 1.0 = 5cm

def get_yaw(body_id):
    """body_id의 Z축 회전 각도(라디안)를 반환"""
    mat = env.sim.data.body_xmat[body_id].reshape(3, 3)
    return np.arctan2(mat[1, 0], mat[0, 0])

def align_yaw(target_body_id, target_xy, grip, tol=0.03):
    """진동 없이 손목 각도와 x, y 위치를 안정적으로 정렬"""
    YAW_MAX = 1.5   # 0.5 -> 1.5로 늘려서(게인을 낮춰서) 부드럽게 감속
    n = 0
    while True:
        pos = env.sim.data.body_xpos[EEF]
        eef_yaw = get_yaw(EEF)
        cube_yaw = get_yaw(target_body_id)
        
        # 1. 부호는 원래대로 (+): 월드 Z축 기준 오차
        yaw_err = ((cube_yaw - eef_yaw + np.pi / 4) % (np.pi / 2)) - np.pi / 4
        
        err_x = target_xy[0] - pos[0]
        err_y = target_xy[1] - pos[1]
        
        # 종료 조건: 각도 오차 ~1.7도 이내 & 위치 오차 2mm 이내
        if (abs(yaw_err) <= tol and abs(err_x) <= 0.001 and abs(err_y) <= 0.001) or n >= 500:
            return n
            
        action = np.zeros(7)
        action[0] = np.clip(err_x / STEP_MAX, -1, 1)
        action[1] = np.clip(err_y / STEP_MAX, -1, 1)
        
        # 2. 이미 각도가 얼추 맞았으면 회전 명령을 0으로 꺼서 미세 떨림 방지
        if abs(yaw_err) > tol:
            action[5] = np.clip(yaw_err / YAW_MAX, -0.5, 0.5)  # 최대 회전 속도도 0.5로 제한
            
        action[6] = grip
        env.step(action)
        env.render()
        n += 1

def move_axis(axis, target, tol, grip):
    """axis(0=x, 1=y, 2=z) 방향으로 target까지 이동. 걸린 스텝 수를 돌려준다."""
    n = 0
    while True:
        pos = env.sim.data.body_xpos[EEF]
        err = target - pos[axis]                # 남은 거리
        if abs(err) <= tol or n >= 500:         # 도착 또는 안전장치
            return n
        action = np.zeros(7)
        action[axis] = np.clip(err / STEP_MAX, -1, 1)
        action[6] = grip                        # -1 열기, 1 닫기
        env.step(action)
        env.render()
        n += 1

    
ok = False
try:
    move_axis(0, cube_pos[0], 0.001, -1)    # x축 이동 (그리퍼 열림)
    move_axis(1, cube_pos[1], 0.001, -1)    # y축 이동 
    align_yaw(CUBE, cube_pos[:2], grip=-1)
    move_axis(2, cube_pos[2], 0.01, -1)    # z축 : 큐브 높이까지

    for _ in range(15):         # 큐브를 잡는 단계
        env.step(np.array([0,0,0,0,0,0,1]))

    move_axis(2, robot_pos_init[2], 0.01, 1)    # 들어 올리기 (닫은 채)

    for _ in range(30):        # 유지
        env.step(np.array([0,0,0,0,0,0,1]))

    move_axis(0, cube2_pos[0], 0.001, 1)    # x축 이동 (그리퍼 열림)
    move_axis(1, cube2_pos[1], 0.001, 1)    # y축 이동 
    align_yaw(CUBE2, cube2_pos[:2], grip=1)
    move_axis(2, cube2_pos[2], 0.07, 1)    # z축 : 큐브 높이까지

    for _ in range(15):
        env.step(np.array([0,0,0,0,0,0,-1]))

    move_axis(2, robot_pos_init[2], 0.01, -1)
#
    move_axis(0, cube3_pos[0], 0.001, -1)    # x축 이동 (그리퍼 열림)
    move_axis(1, cube3_pos[1], 0.001, -1)    # y축 이동 
    align_yaw(CUBE3, cube3_pos[:2], grip=-1)
    move_axis(2, cube3_pos[2], 0.01, -1)    # z축 : 큐브 높이까지

    for _ in range(15):         # 큐브를 잡는 단계
        env.step(np.array([0,0,0,0,0,0,1]))

    move_axis(2, robot_pos_init[2], 0.01, 1)    # 들어 올리기 (닫은 채)

    for _ in range(30):        # 유지
        env.step(np.array([0,0,0,0,0,0,1]))

    move_axis(0, cube2_pos[0], 0.001, 1)    # x축 이동 (그리퍼 열림)
    move_axis(1, cube2_pos[1], 0.001, 1)    # y축 이동 
    align_yaw(CUBE2, cube2_pos[:2], grip=1)
    move_axis(2, cube2_pos[2], 0.12, 1)    # z축 : 큐브 높이까지

    for _ in range(15):
        env.step(np.array([0,0,0,0,0,0,-1]))

    move_axis(2, robot_pos_init[2], 0.01, -1)

    for _ in range(100):        # 유지
        env.step(np.array([0,0,0,0,0,0,-1]))

    print("성공: ", env._check_success())
    ok = True

except KeyboardInterrupt:                           # Ctrl+C로 멈춘 경우
    print("\n사용자가 중단했습니다.")

except Exception:
    traceback.print_exc()                           # 그 밖의 오류 : 내용을 보여 준다
finally:                                            # 정상 종료 · 오류 · Ctrl+C 모두 여기를 지남
    env.close()                                     # 시뮬레이션 창 닫기
    print("종료합니다.")                              
    sys.stdout.flush()
    os._exit(0 if ok else 1)                        # 남은 창 스레드까지 정리하고 바로 종료