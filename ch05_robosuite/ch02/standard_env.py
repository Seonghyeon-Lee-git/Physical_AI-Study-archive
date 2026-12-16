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

N_STEPS = 1000      # 실행할 스텝 수 (horizon 기본값 1000)
END_PAUSE = 2.0     # 끝난 뒤 마지막 화면을 보여 줄 시간 [초]

ok = False
try:
    for i in range(N_STEPS):
        # action = np.random.rand(env.action_dim)   # 무작위 행동 (Panda: 7차원)
        action = np.zeros(env.action_dim)           # 팔을 멈춰 두고 물체만 볼 때
        obs, reward, done, info = env.step(action)  # 한 스텝 진행
        env.render()                                # 화면 표시
        if done:                                    # horizon에 도달하면 종료
            break
    print(f"{i + 1} 스텝 실행 완료")
    ok = True
    time.sleep(END_PAUSE)                           # 마지막 화면을 잠깐 보여 줌

except KeyboardInterrupt:                           # Ctrl+C로 멈춘 경우
    print("\n사용자가 중단했습니다.")

except Exception:
    traceback.print_exc()                           # 그 밖의 오류 : 내용을 보여 준다
finally:                                            # 정상 종료 · 오류 · Ctrl+C 모두 여기를 지남
    env.close()                                     # 시뮬레이션 창 닫기
    print("종료합니다.")                              
    sys.stdout.flush()
    os._exit(0 if ok else 1)                        # 남은 창 스레드까지 정리하고 바로 종료