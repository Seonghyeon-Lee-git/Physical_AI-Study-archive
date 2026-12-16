import os
import sys
import time
import traceback

import cv2
import mujoco
import numpy as np

XML_PATH = "mujoco_menagerie/franka_emika_panda/pick_place_scene.xml"
CAM_HEIGHT = 840
CAM_WIDTH = 840
STEP_MAX = 0.015                 # 스텝당 최대 작업 공간 이동 [m]
MAX_STEPS = 600
FORCE_DELTA_LIMIT = 3.0          # 공중 기준값 대비 접촉력 증가 임계치 [N]
TARGET_OFFSET_XY = np.array([0.05, 0.15])  # 테이블 중심 기준 내려놓을 오프셋 [m]


def build_model(xml_path):
    # 1. 테이블 높이를 XML에서 동적으로 계산
    probe_model = mujoco.MjModel.from_xml_path(xml_path)
    probe_data = mujoco.MjData(probe_model)
    mujoco.mj_forward(probe_model, probe_data)
    table_gid = mujoco.mj_name2id(probe_model, mujoco.mjtObj.mjOBJ_GEOM, "table_geom")
    table_top_z = float(probe_data.geom_xpos[table_gid][2] + probe_model.geom_size[table_gid][2])

    # 2. MjSpec으로 로봇 베이스(link0)를 테이블 높이에 맞추고 그리퍼 끝점 사이트·힘 센서 부착
    spec = mujoco.MjSpec.from_file(xml_path)
    link0 = spec.body("link0")
    if link0 is not None:
        link0.pos = [0.0, 0.0, table_top_z]

    hand_body = spec.body("hand")
    if hand_body is None:
        hand_body = spec.body("link7")

    site = hand_body.add_site()
    site.name = "attachment_site"
    site.pos = [0.0, 0.0, 0.1034]  # Panda 두 손가락 고무 패드 정중앙 오프셋

    sensor = spec.add_sensor()
    sensor.name = "ee_force"
    sensor.type = mujoco.mjtSensor.mjSENS_FORCE
    sensor.objtype = mujoco.mjtObj.mjOBJ_SITE
    sensor.objname = "attachment_site"

    return spec.compile()


model = build_model(XML_PATH)
data = mujoco.MjData(model)
renderer = mujoco.Renderer(model, height=CAM_HEIGHT, width=CAM_WIDTH)

# --- 모델에서 모든 ID 및 물리 치수 동적 조회 ---
SITE_ID = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "attachment_site")
CUBE_BODY_ID = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "cube_main")
CUBE_GEOM_ID = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "cube_geom")
CUBE_JNT_ID = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "cube_joint")
CUBE_QPOS_ADR = int(model.jnt_qposadr[CUBE_JNT_ID])
TABLE_GEOM_ID = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "table_geom")
SENSOR_ADR = int(model.sensor_adr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SENSOR, "ee_force")])

mujoco.mj_forward(model, data)
TABLE_CENTER_XY = data.geom_xpos[TABLE_GEOM_ID][:2].copy()
TABLE_TOP_Z = float(data.geom_xpos[TABLE_GEOM_ID][2] + model.geom_size[TABLE_GEOM_ID][2])
CUBE_HALF = float(model.geom_size[CUBE_GEOM_ID][2])
INIT_Z = TABLE_TOP_Z + 0.35
TARGET_XY = TABLE_CENTER_XY + TARGET_OFFSET_XY

# 팔 액추에이터(힌지 관절 구동) vs 그리퍼 액추에이터 자동 분리
ARM_ACT_IDS, ARM_QPOS_ADRS, ARM_DOF_ADRS = [], [], []
GRIP_ACT_ID = None
for a in range(model.nu):
    trntype = model.actuator_trntype[a]
    if trntype == mujoco.mjtTrn.mjTRN_JOINT:
        jnt_id = int(model.actuator_trnid[a, 0])
        if model.jnt_type[jnt_id] == mujoco.mjtJoint.mjJNT_HINGE:
            ARM_ACT_IDS.append(a)
            ARM_QPOS_ADRS.append(int(model.jnt_qposadr[jnt_id]))
            ARM_DOF_ADRS.append(int(model.jnt_dofadr[jnt_id]))
        else:
            GRIP_ACT_ID = a
    elif trntype == mujoco.mjtTrn.mjTRN_TENDON:
        GRIP_ACT_ID = a

ARM_ACT_IDS = np.array(ARM_ACT_IDS, dtype=int)
ARM_QPOS_ADRS = np.array(ARM_QPOS_ADRS, dtype=int)
ARM_DOF_ADRS = np.array(ARM_DOF_ADRS, dtype=int)
ARM_CTRL_LOW = model.actuator_ctrlrange[ARM_ACT_IDS, 0]
ARM_CTRL_HIGH = model.actuator_ctrlrange[ARM_ACT_IDS, 1]
GRIP_CLOSE_VAL, GRIP_OPEN_VAL = model.actuator_ctrlrange[GRIP_ACT_ID]

# 그리퍼 슬라이드 관절(손가락) 열림 최대값 자동 조회
FINGER_QPOS_ADRS, FINGER_OPEN_POS = [], []
for j in range(model.njnt):
    if model.jnt_type[j] == mujoco.mjtJoint.mjJNT_SLIDE:
        FINGER_QPOS_ADRS.append(int(model.jnt_qposadr[j]))
        FINGER_OPEN_POS.append(float(model.jnt_range[j, 1]))

# 초기 홈 자세: 키프레임이 있으면 우선 사용, 없으면 수직 하향 안전 자세 계산
if model.nkey > 0:
    HOME_ARM_Q = model.key_qpos[0, ARM_QPOS_ADRS].copy()
else:
    HOME_ARM_Q = np.array([0.0, -0.3, 0.0, -2.2, 0.0, 1.9, np.pi / 4.0])


def reset_env():
    mujoco.mj_resetData(model, data)
    data.qpos[ARM_QPOS_ADRS] = HOME_ARM_Q
    for adr, open_pos in zip(FINGER_QPOS_ADRS, FINGER_OPEN_POS):
        data.qpos[adr] = open_pos
    data.ctrl[ARM_ACT_IDS] = HOME_ARM_Q
    data.ctrl[GRIP_ACT_ID] = GRIP_OPEN_VAL

    # 테이블 중앙 부근에 큐브 랜덤 배치 (로봇 초기 위치와 겹치지 않도록 배치)
    rand_xy = TABLE_CENTER_XY + np.random.uniform(-0.07, 0.07, size=2)
    data.qpos[CUBE_QPOS_ADR : CUBE_QPOS_ADR + 3] = [rand_xy[0], rand_xy[1], TABLE_TOP_Z + CUBE_HALF]
    data.qpos[CUBE_QPOS_ADR + 3 : CUBE_QPOS_ADR + 7] = [1.0, 0.0, 0.0, 0.0]
    mujoco.mj_forward(model, data)


def get_camera_obs(cam_name):
    cam_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, cam_name)
    renderer.update_scene(data, camera=cam_id)
    rgb = renderer.render().copy()

    renderer.enable_depth_rendering()
    depth = renderer.render().copy()
    renderer.disable_depth_rendering()
    return rgb, depth


def show(name, rgb, wait=1):
    cv2.imshow(name, cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    cv2.waitKey(wait)


def pixel_to_world(u, v, depth_map, cam_name):
    cam_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, cam_name)
    fovy = model.cam_fovy[cam_id]
    f = 0.5 * CAM_HEIGHT / np.tan(np.deg2rad(fovy) / 2.0)
    cx, cy = (CAM_WIDTH - 1) / 2.0, (CAM_HEIGHT - 1) / 2.0

    z = float(depth_map[v, u])
    x_cam = (u - cx) * z / f
    y_cam = -(v - cy) * z / f
    z_cam = -z

    cam_pos = data.cam_xpos[cam_id]
    cam_rot = data.cam_xmat[cam_id].reshape(3, 3)
    return cam_pos + cam_rot @ np.array([x_cam, y_cam, z_cam])


def step_ik(target_pos, target_quat, grip_open):
    """Damped Least Squares IK + Nullspace 자세 안정화 제어"""
    cur_pos = data.site_xpos[SITE_ID]
    cur_quat = np.zeros(4)
    mujoco.mju_mat2Quat(cur_quat, data.site_xmat[SITE_ID])

    pos_err = target_pos - cur_pos
    neg_cur_quat = np.zeros(4)
    err_quat = np.zeros(4)
    rot_err = np.zeros(3)
    mujoco.mju_negQuat(neg_cur_quat, cur_quat)
    mujoco.mju_mulQuat(err_quat, target_quat, neg_cur_quat)
    mujoco.mju_quat2Vel(rot_err, err_quat, 1.0)

    dx = np.concatenate([pos_err, 0.5 * rot_err])

    jacp = np.zeros((3, model.nv))
    jacr = np.zeros((3, model.nv))
    mujoco.mj_jacSite(model, data, jacp, jacr, SITE_ID)
    J = np.vstack([jacp[:, ARM_DOF_ADRS], jacr[:, ARM_DOF_ADRS]])

    damping = 0.05
    J_pinv = J.T @ np.linalg.inv(J @ J.T + (damping ** 2) * np.eye(6))

    q_cur = data.qpos[ARM_QPOS_ADRS]
    null_proj = np.eye(len(ARM_DOF_ADRS)) - J_pinv @ J
    dq = J_pinv @ dx + null_proj @ (0.05 * (HOME_ARM_Q - q_cur))
    dq = np.clip(dq, -0.05, 0.05)

    data.ctrl[ARM_ACT_IDS] = np.clip(q_cur + dq, ARM_CTRL_LOW, ARM_CTRL_HIGH)
    data.ctrl[GRIP_ACT_ID] = GRIP_OPEN_VAL if grip_open else GRIP_CLOSE_VAL

    for _ in range(10):
        mujoco.mj_step(model, data)


def move_axis(axis, target, tol, grip_open, target_quat, check_force=False, hold_xy=None):
    # 이동 전 나머지 축 좌표를 고정해 누적 처짐 방지
    goal_pos = data.site_xpos[SITE_ID].copy()
    goal_pos[axis] = target
    if hold_xy is not None:
        goal_pos[0] = hold_xy[0]
        goal_pos[1] = hold_xy[1]

    # 접촉 감지 모드일 경우 현재 공중 상태의 자중을 영점(tare)으로 기록
    base_fz = float(data.sensordata[SENSOR_ADR + 2]) if check_force else 0.0

    for n in range(MAX_STEPS):
        cur_pos = data.site_xpos[SITE_ID].copy()
        if abs(goal_pos[axis] - cur_pos[axis]) <= tol:
            return n, "도달"

        diff = goal_pos - cur_pos
        dist = float(np.linalg.norm(diff))
        step_target = cur_pos + diff * (STEP_MAX / dist) if dist > STEP_MAX else goal_pos

        step_ik(step_target, target_quat, grip_open)

        if check_force and n > 5:
            delta_fz = abs(float(data.sensordata[SENSOR_ADR + 2]) - base_fz)
            if delta_fz > FORCE_DELTA_LIMIT:
                return n, "힘 감지"

        if n % 4 == 0:
            rgb, _ = get_camera_obs("agentview")
            show("agentview", rgb)

    return MAX_STEPS, "시간 초과"


def hold(grip_open, steps, target_quat):
    hold_pos = data.site_xpos[SITE_ID].copy()
    for i in range(steps):
        step_ik(hold_pos, target_quat, grip_open)
        if i % 3 == 0:
            rgb, _ = get_camera_obs("agentview")
            show("agentview", rgb)


def move_to_joints(target_q, grip_open, steps=50):
    """관절 공간에서 목표 자세로 부드럽게 보간 이동"""
    start_q = data.qpos[ARM_QPOS_ADRS].copy()
    target_q = np.clip(target_q, ARM_CTRL_LOW, ARM_CTRL_HIGH)
    for i in range(1, steps + 1):
        alpha = i / steps
        data.ctrl[ARM_ACT_IDS] = (1.0 - alpha) * start_q + alpha * target_q
        data.ctrl[GRIP_ACT_ID] = GRIP_OPEN_VAL if grip_open else GRIP_CLOSE_VAL
        for _ in range(10):
            mujoco.mj_step(model, data)
        if i % 3 == 0:
            rgb, _ = get_camera_obs("agentview")
            show("agentview", rgb)


def detect_cube():
    # 1. 버드뷰 시야를 가리지 않도록 베이스 1번 관절을 옆으로 90도 회전
    scan_q = HOME_ARM_Q.copy()
    scan_q[0] = np.clip(HOME_ARM_Q[0] + np.pi / 2.0, ARM_CTRL_LOW[0], ARM_CTRL_HIGH[0])
    move_to_joints(scan_q, grip_open=True, steps=45)

    color, depth_img = get_camera_obs("birdview")

    # 2. 촬영 직후 작업 자세(HOME_ARM_Q)로 복귀
    move_to_joints(HOME_ARM_Q, grip_open=True, steps=45)

    # HSV 색공간으로 빨간 큐브 검출
    hsv = cv2.cvtColor(color, cv2.COLOR_RGB2HSV)
    mask1 = cv2.inRange(hsv, np.array([0, 80, 40]), np.array([10, 255, 255]))
    mask2 = cv2.inRange(hsv, np.array([170, 80, 40]), np.array([180, 255, 255]))
    red_mask = cv2.bitwise_or(mask1, mask2)

    contours, _ = cv2.findContours(red_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        show("birdview", color)
        print("빨간 큐브를 찾지 못했습니다.")
        return None

    largest = max(contours, key=cv2.contourArea)
    M = cv2.moments(largest)
    if M["m00"] == 0:
        return None

    u = int(M["m10"] / M["m00"])
    v = int(M["m01"] / M["m00"])

    vis = color.copy()
    cv2.drawMarker(vis, (u, v), (0, 255, 0), cv2.MARKER_CROSS, 20, 2)
    show("birdview", vis)

    cube_world = pixel_to_world(u, v, depth_img, "birdview")
    real_pos = data.xpos[CUBE_BODY_ID]

    print(f"cube_pos (카메라) : {np.round(cube_world, 4)}")
    print(f"real_pos (실제)   : {np.round(real_pos, 4)}")
    print(f"검출 오차 [cm]    : {np.round((cube_world - real_pos) * 100, 2)}")
    return cube_world


ok = False
try:
    for trial in range(5):
        print(f"\n--- Trial {trial + 1} 시작 ---")
        reset_env()

        init_quat = np.zeros(4)
        mujoco.mju_mat2Quat(init_quat, data.site_xmat[SITE_ID])

        cube = detect_cube()
        if cube is None:
            continue

        # 1. 큐브 위로 이동 후 큐브 중심 높이로 하강
        print("1. 큐브 위로 이동 및 하강")
        move_axis(0, cube[0], 0.002, True, init_quat)
        move_axis(1, cube[1], 0.002, True, init_quat)
        move_axis(2, cube[2] - CUBE_HALF, 0.003, True, init_quat, hold_xy=cube[:2])

        # 2. 그리퍼 닫고 들어올리기
        print("2. 큐브 파지 및 들어올리기")
        hold(False, 35, init_quat)
        move_axis(2, INIT_Z, 0.01, False, init_quat)

        # 3. 목표 위치로 이동 후 접촉 감지될 때까지 하강
        print("3. 목표 위치 이동 및 내려놓기")
        move_axis(0, TARGET_XY[0], 0.002, False, init_quat)
        move_axis(1, TARGET_XY[1], 0.002, False, init_quat)
        steps, status = move_axis(2, TABLE_TOP_Z, 0.003, False, init_quat, check_force=True, hold_xy=TARGET_XY)
        print(f"   -> 하강 결과: {status} ({steps}스텝)")
        hold(True, 20, init_quat)

        # 4. 복귀 및 오차 출력
        move_axis(2, INIT_Z, 0.01, True, init_quat)
        final_cube = data.xpos[CUBE_BODY_ID]
        dist_xy = (TARGET_XY - final_cube[:2]) * 100
        print(f"4. 완료 - 목표 거리 차이(X, Y) [cm]: ({dist_xy[0]:.2f}, {dist_xy[1]:.2f})")

    ok = True
    time.sleep(2.0)
except KeyboardInterrupt:
    print("\n중단되었습니다.")
except Exception:
    traceback.print_exc()
finally:
    renderer.close()
    cv2.destroyAllWindows()
    sys.stdout.flush()
    os._exit(0 if ok else 1)