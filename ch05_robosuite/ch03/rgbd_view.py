"""
rgbd_view.py - 같은 카메라의 RGB(색)와 Depth(거리)를 나란히 보여 준다.

기준 버전   : robosuite 1.5.2, mujoco 3.9.x (3.10 미만)
실행       : python rgbd_view.py        (종료 : 창에서 q 또는 Esc)
필요       : opencv-python, h5py (camera_utils import에 필요)

check_camera.py에 깊이 이미지를 더한 것
"""
import cv2
import numpy as np
import robosuite as suite
import robosuite.macros as macros
from robosuite import load_composite_controller_config
from robosuite.utils.camera_utils import get_real_depth_map

macros.IMAGE_CONVENTION = "opencv"      # 이미지 위쪽 = 실제 위쪽 (suite.make 전에 설정)

CAM = "birdview"                            # 위에서 내려다보는 카메라 (agentview로 바꿔도 됨)
SIZE = 480                                  # 이미지 크기 [픽셀]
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
    camera_names = [CAM],
    camera_heights = SIZE,
    camera_widths = SIZE,
    camera_depths = True,           # 깊이 이미지 추가 → RGB-D
)

# 환경 초기화
obs = env.reset()


    

for i in range(N_STEPS):
    action = np.random.randn(env.action_dim) * 0.3    # 무작위 행동
    obs, reward, done, info = env.step(action)

    # RGB : robosuite는 RGB, OpenCV는 BGR
    rgb = obs[f"{CAM}_image"]
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    # Depth : 0~1 정규화 값 → 실제 거리 [m] → 보기 좋게 색 입히기
    depth_m = get_real_depth_map(env.sim, obs[f"{CAM}_depth"])[...,0]   # (H, W) [m]
    near, far = np.percentile(depth_m, 1), np.percentile(depth_m, 99)   # 화면에 보이는 거리 범위
    # np.percentile(배열, 백분위)는 배열 안의 모든 숫자를 가장 작은 값부터 가장 큰 값까지 크기순으로 일렬로 줄 세웠을 때, 앞에서 몇 퍼센트(%) 위치에 있는 숫자를 뽑아주는 함수
    depth_8u = np.clip((depth_m - near) / (far - near + 1e-6) * 255, 0, 255).astype(np.uint8)
    # 미터(m) 단위의 소수점 거리 데이터(depth_m)를 OpenCV나 모니터 화면에 이미지로 띄울 수 있도록 0 ~ 255 사이의 정수(uint8) 픽셀 밝기 값으로 변환(정규화)
    # (depth_m - near) / (far - near + 1e-6) -> 0.0 ~ 1.0으로 비율 맞추기 1e-6 더한 이유는 화면이 평평하면 분모에 0이 들어가서 오류나오는걸 막기위해
    # *255는 밝기로 바꾸기 위해서 곱한것 np.clip은 값이 튀어서 0보다 작아지거나 255보다 커지는걸 막기위해 .astype(np.uint8)는 float형태의 값을 uint8로 바꿔주기 위해
    depth_color = cv2.applyColorMap(255 - depth_8u, cv2.COLORMAP_JET)   # 가까울수록 빨강
    # applyColorMap 이 함수를 통해 가까울수록 255고 멀면 0인데 COLORMAP_JET이 색상표가 BGR로 가까우면 [0,0,255] 가장 멀면 [255,0,0] 이런식으로 바꿔줌

    # 글자 넣고 나란히 붙이기
    cv2.putText(bgr, "RGB", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
    cv2.putText(depth_color, f"Depth {near:.2f}~{far:.2f} m", (10, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    cv2.imshow("RGB-D", np.hstack([bgr, depth_color]))

    key = cv2.waitKey(1) & 0xFF
    if key in (ord("q"), 27) or done:
        break
        
cv2.destroyAllWindows()
env.close()