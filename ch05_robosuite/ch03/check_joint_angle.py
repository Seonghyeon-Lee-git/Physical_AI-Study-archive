"""
check_joint_angle.py - 관절 각도를 확인한다.

기준 버전   : robosuite 1.5.2, mujoco 3.9.x (3.10 미만)
실행       : python check_joint_angle.py

"""
import os
import sys
import time
import traceback

import numpy as np
import robosuite as suite
from robosuite import load_composite_controller_config

N_STEPS = 1000      # 실행할 스텝 수
END_PAUSE = 2.0     # 끝난 뒤 화면 유지 [초]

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

robot = env.robots[0]       # 시뮬레이션 안의 첫 번째(현재 활성) 로봇
    
ok = False
try:
    for i in range(N_STEPS):
        action = np.random.randn(env.action_dim)    # 무작위 행동
        obs, reward, done, info = env.step(action)

        joint_angle = robot._joint_positions        # 관절 각도 7개 [rad]
        # joint_angle = obs["robot0_joint_pos"]     # 관측값으로 얻어도 같다
        print(f"joint angle : {np.round(joint_angle, 4)}")

        env.render()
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