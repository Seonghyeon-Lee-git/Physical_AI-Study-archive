"""
train_yolo.py - make_pick_place_dataset.py로 만든 데이터로 YOLOv8n을 다시 학습한다.

기준 버전 : ultralytics 8.x (pip install ultralytics)
실행      : python train_yolo.py   (custom.yaml, datasets 폴더와 같은 폴더에서)
결과      : runs/detect/train/weights/best.pt, last.pt  (두 번째 실행부터는 train2, train3 ...)
"""
import torch
from ultralytics import YOLO

EPOCHS = 100        # 학습 반복 횟수 (이전버전과 같음)
IMGSZ = 640         # 학습 이미지 크기 (840x840 이미지를 640으로 줄여 학습)

if __name__ == "__main__":
    # YOLOv8 모델 로드 : COCO 데이터셋으로 사전 학습된 가중치 (처음 실행 시 자동 다운로드)
    model = YOLO("yolov8n.pt")

    # YOLOv8 학습
    device = 0 if torch.cuda.is_available() else "cpu"
    print(f"학습 장치 : {'GPU' if device == 0 else 'CPU'}")
    results = model.train(data="custom.yaml", epochs=EPOCHS, imgsz=IMGSZ, device=device)
    print(f"결과 폴더 : {results.save_dir}")