"""
check_force.py - 엔드 이펙터의 힘 센서(ee_force) 값을 읽어, 닿으면 멈추고 물러나게 한다.

기준 버전   : robosuite 1.5.2, mujoco 3.9.x (3.10 미만)
실행       : python check_force.py

무엇이 달라 보이나
    FORCE_CHECK = True  : 테이블에 닿는 순간 멈추고 → 곧바로 10cm 위로 물러난다 (충돌 감지 → 회피)
    FORCE_CHECK = False : 닿아도 PRESS_SEC초 동안 계속 누르고, 물러나지 않은 채 끝난다
    터미널에는 내려가는 동안의 높이 · 힘(Fz)과 마지막 요약(누른 시간, 최대 힘)이 출력된다

측정값 (2026-12-10, 실제 실행)
    - 공중 : Fz ≈ -5N  (그리퍼 자체 무게)
    - 테이블 접촉 : Fz ≈ +160 ~ +205N
    - FORCE_LIMIT = 10N이면 공중에서는 멈추지 않고 접촉하면 바로 멈춘다
"""
import os
import sys
import time
import traceback

import numpy as np
import robosuite as suite
from robosuite import load_composite_controller_config

# 옵션
FORCE_CHECK = True     # True: 닿으면 멈추고 물러남 / False: 계속 누름
FORCE_LIMIT = 10.0      # [N]이 값보다 Fz가 크면 '닿았다'고 판단
PRESS_SEC = 5.0         # False일 때 닿은 뒤 계속 누르는 시간 [초] (시뮬레이션 시간)
BACK_OFF = 0.10         # True일 때 물러나는 높이 [m]
PRINT_EVERY = 3         # 몇 스텝마다 높이 · 힘을 출력할지
STEP_MAX = 0.05         # OSC_POSE : 행동 1.0 = 5cm
MAX_STEPS = 300
END_PAUSE = 3.0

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
    horizon=3000,
)

# 환경 초기화
env.reset()

robot = env.robots[0]       # 시뮬레이션 안의 첫 번째(현재 활성) 로봇
EEF = env.sim.model.body_name2id("gripper0_right_eef")  # 그리퍼 끝
CUBE = env.sim.model.body_name2id("cube_main")
robot_pos_init = env.sim.data.body_xpos[EEF].copy()  # 로봇 말단 위치 [x,y,z]
cube_pos = env.sim.data.body_xpos[CUBE].copy()  # 큐브 위치
DT = 1.0 / env.control_freq           # 한 스텝 = 0.05초 (20Hz)


def ee_force_z():
    """엔드 이펙터 힘 센서의 z 성분 [N]"""
    return robot.ee_force["right"][2]

def step_toward(axis, target, grip=-1):
    """axis 방향으로 target을 향해 한 스텝 움직인다"""
    err = target - env.sim.data.body_xpos[EEF][axis]
    action = np.zeros(7)
    action[axis] = np.clip(err / STEP_MAX, -1, 1)
    action[6] = grip
    env.step(action)
    env.render()
    return err

def move_axis(axis, target, tol):
    for n in range(MAX_STEPS):
        if abs(step_toward(axis,target)) <= tol:
            return n
    return MAX_STEPS


ok = False
try:
    print(f"FORCE_CHECK = {FORCE_CHECK}   (FORCE_LIMIT = {FORCE_LIMIT}N)")
    move_axis(0, cube_pos[0], 0.001)
    move_axis(1, cube_pos[1], 0.001)
    print(f"공중에서의 힘 : Fz = {ee_force_z():.1f}N (그리퍼 무게)\n")
    t = robot.ee_torque["right"]
    print(f"토크 힘 : {t}")

    # -- 큐브 중심보다 3cm 아래를 목표로 하강 → 테이블에 닿는다 --
    z_target = cube_pos[2] - 0.03
    contact_step, press_steps, max_f = None, 0, ee_force_z()
    print("step     높이[m]     Fz[N]")
    for n in range(MAX_STEPS):
        step_toward(2, z_target)
        fz = ee_force_z()
        max_f = max(max_f, fz)
        if n % PRINT_EVERY == 0:
            print(f"{n:5d}     {env.sim.data.body_xpos[EEF][2]:.3f}     {fz:8.1f}")

        if fz > FORCE_LIMIT:            # 닿았다
            if contact_step is None:
                contact_step = n
                print(f"--> {n} 스텝에서 접촉 (Fz = {fz:.1f}N)")
            if FORCE_CHECK:             # True: 바로 멈춤
                print("--> FORCE_CHECK = True : 하강 정지, 위로 물러남")
                break
            press_steps += 1            # False: 계속 누름
            if press_steps * DT >= PRESS_SEC:
                print(f"--> FORCE_CHECK = False : {PRESS_SEC:.0f}초 동안 계속 누른 뒤 종료")
                break

    if FORCE_CHECK:
        move_axis(2, env.sim.data.body_xpos[EEF][2] + BACK_OFF, 0.01)

    print("\n-- 요약 -------------------------")
    print(f"FORCE_CHECK    : {FORCE_CHECK}")
    print(f"접촉 시점    : {contact_step} 스텝")
    print(f"접촉 후 누른 시간    : {press_steps * DT:.2f}초 ({press_steps} 스텝)")
    print(f"최대 힘    : {max_f:.1f}N")
    print(f"마지막 높이    : {env.sim.data.body_xpos[EEF][2]:.3f}m"
          f"({'물러남' if FORCE_CHECK else '테이블을 누른 채'})")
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