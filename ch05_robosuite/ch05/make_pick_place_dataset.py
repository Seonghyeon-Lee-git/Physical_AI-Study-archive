"""
make_pick_place_dataset.py - PickPlace 작업대(bin1)의 버드뷰 이미지를 모아 YOLO 학습 데이터를 만든다.

기준 버전 : robosuite 1.5.2, mujoco 3.9.x, opencv-python
실행     : python make_pick_place_dataset.py
결과     : datasets/train/images/birdview_0000.jpg ~ (DATASET_NUMS - VAL_NUMS)장
           datasets/val/images/   birdview_00xx.jpg  (마지막 VAL_NUMS장)
           AUTO_LABEL = True 이면 같은 이름의 YOLO 라벨(.txt)도 labels 폴더에 자동 저장
"""
import os
import sys
import traceback

import cv2
import numpy as np
import robosuite as suite
import robosuite.macros as macros
from robosuite import load_composite_controller_config

macros.IMAGE_CONVENTION = "opencv"  # suite.make 전에 설정

DATASET_NUMS = 50           # 수집할 데이터 개수
VAL_NUMS = 5                # 그중 검증(val)용 개수 (이천버전 : 학습 45장 / 검증 5장)
AUTO_LABEL = False          # True : 라벨 파일 자동 생성 / False : 이미지만 저장 (labelImg로 직접 라벨링)
SAVE_DIR = "datasets"       # custom.yaml의 path와 같아야 함
BIRDVIEW_POS = [0.1, -0.25, 1.5]
AGENTVIEW_POS = [1.1, 0, 2.2]

# custom.yaml의 클래스 번호와 같은 순서 (robosuite 물체 이름 -> 클래스 번호)
CLASS_IDS = {"Milk": 0, "Bread": 1, "Can": 2, "Cereal": 3}
MIN_PIXELS = 30             # 이보다 적게 보이는 물체(다른 물체에 거의 가려짐)는 라벨에서 제외


class place_solver(object):
    def __init__(self, dataset_nums, cam_height, cam_width):
        self.dataset_nums = dataset_nums    # 수집할 데이터 개수
        self.cam_height = cam_height        # 이미지 크기 설정 (높이)
        self.cam_width = cam_width          # 이미지 크기 설정 (너비)
        self.act_period = 5                 # 홈 포즈 이동 행동값 = 1/act_period
        self.init_z_pos = 1.2               # 로봇 초기 높이 (단위 : meter)

        config = load_composite_controller_config(robot="UR5e")

        # 환경 인스턴스 생성
        self.env = suite.make(
            env_name="PickPlace",
            robots="UR5e",
            controller_configs=config,

            has_renderer=False,
            has_offscreen_renderer=True,
            use_camera_obs=True,
            camera_depths=True,

            camera_names=["agentview", "birdview"],
            camera_heights=self.cam_height,
            camera_widths=self.cam_width,
        )
        self.env.reset()
        self.eef_id = self.env.sim.model.body_name2id("gripper0_right_eef")

    def set_camera_pos(self, name, pos):
        cam_id = self.env.sim.model.camera_name2id(name)
        self.env.sim.model.cam_pos[cam_id] = pos
        self.env.sim.forward()

    def object_mask_image(self):
        """버드뷰 분할(segmentation) 이미지 : 각 픽셀에 보이는 물체 이름 번호 (-1 = 물체 아님)
        카메라 관측값 대신 마지막 한 장면만 직접 렌더링한다 (camera_segmentations 옵션은 매 스텝 계산해 매우 느림)"""
        seg = self.env.sim.render(camera_name="birdview", width=self.cam_width, height=self.cam_height,
                                  depth=False, segmentation=True)
        geom_ids = seg[::-1, :, 1]                  # opencv 방향(위아래 뒤집기), 채널 1 = geom 번호
        names = list(self.env.model.instances_to_ids.keys())
        lut = np.full(self.env.sim.model.ngeom, -1)  # geom 번호 -> 물체 이름 번호
        for gid, inst in self.env.model.geom_ids_to_instances.items():
            lut[gid] = names.index(inst)
        mask = np.where(geom_ids >= 0, lut[np.clip(geom_ids, 0, None)], -1)
        return mask, names

    def yolo_labels(self):
        """분할 이미지 -> YOLO 라벨 줄 목록 ('클래스 x중심 y중심 폭 높이', 0~1 정규화)"""
        mask, names = self.object_mask_image()
        lines = []
        for name, cls in CLASS_IDS.items():
            ys, xs = np.where(mask == names.index(name))
            if len(xs) < MIN_PIXELS:
                continue
            x1, x2, y1, y2 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
            lines.append(f"{cls} {(x1 + x2) / 2 / self.cam_width:.6f} {(y1 + y2) / 2 / self.cam_height:.6f} "
                         f"{(x2 - x1) / self.cam_width:.6f} {(y2 - y1) / self.cam_height:.6f}")
        return lines

if __name__ == "__main__":
    ok = False
    solver = None
    try:
        solver = place_solver(dataset_nums=DATASET_NUMS, cam_height=840, cam_width=840)
        action_to_home = np.array([0, 0, 1 / solver.act_period, 0, 0, 0, 0])

        for split in ["train", "val"]:
            for sub in ["images", "labels"]:
                os.makedirs(os.path.join(SAVE_DIR, split, sub), exist_ok=True)

        for idx in range(solver.dataset_nums):
            # 환경 초기화 -> 물체 배치가 새로 무작위로 정해짐
            solver.env.reset()
            solver.set_camera_pos("birdview", BIRDVIEW_POS)     # reset 뒤에 다시 지정
            solver.set_camera_pos("agentview", AGENTVIEW_POS)

            # 로봇의 홈 포즈로 이동 (버드뷰에서 로봇이 물체를 가리지 않게)
            for n in range(300):
                obs, _, _, _ = solver.env.step(action_to_home)
                robot_pos = solver.env.sim.data.body_xpos[solver.eef_id]
                if abs(robot_pos[2] - solver.init_z_pos) <= 0.05:
                    break

            # 작업대 이미지 저장 (RGB -> BGR : imwrite도 BGR로 저장)
            split = "val" if idx >= solver.dataset_nums - VAL_NUMS else "train"
            name = "birdview_%04d" % idx
            birdview_bgr = cv2.cvtColor(obs["birdview_image"], cv2.COLOR_RGB2BGR)
            if not cv2.imwrite(os.path.join(SAVE_DIR, split, "images", name + ".jpg"), birdview_bgr):
                raise RuntimeError("이미지 저장 실패 : 폴더 경로를 확인하세요")

            msg = ""
            if AUTO_LABEL:
                lines = solver.yolo_labels()
                with open(os.path.join(SAVE_DIR, split, "labels", name + ".txt"), "w") as f:
                    f.write("\n".join(lines) + "\n")
                msg = f", 라벨 {len(lines)}개"
            print(f"[{idx}]'s data save complete. ({split}{msg})", flush=True)
        ok = True
    except KeyboardInterrupt:
        print("\n사용자가 중단했습니다.")
    except Exception:                                     # 그 밖의 오류 : 내용을 보여 준다
        traceback.print_exc()
    finally:
        if solver is not None:
            solver.env.close()
        print("종료합니다.")
        sys.stdout.flush()
        os._exit(0 if ok else 1)