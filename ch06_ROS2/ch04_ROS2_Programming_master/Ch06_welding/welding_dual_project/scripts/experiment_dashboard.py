#!/usr/bin/env python3
import http.server
import json
import queue
import re
import socketserver
import subprocess
import threading
import time

import rclpy
from rclpy.node import Node
from builtin_interfaces.msg import Duration
from controller_manager_msgs.srv import SwitchController
from std_msgs.msg import Empty, Float64, Float64MultiArray, String
from concurrent.futures import ThreadPoolExecutor, wait

# 비드 색칠 방향이 연마 로봇 이동 방향과 반대면 True로 변경하세요.
REVERSE_BEAD_INDEX = False
NUM_SEGMENTS = 24
PORT = 8080

# 상태별 RGBA 색상
COLOR_MAP = {
    'brown': (0.55, 0.35, 0.18, 0.0),   # 미연마 (갈색)
    'ok':    (0.18, 0.82, 0.32, 0.25),  # 알맞음 8~12 N (초록)
    'high':  (0.92, 0.22, 0.22, 0.25),  # 너무 셈 >12 N (빨강)
    'low':   (0.22, 0.56, 0.96, 0.25),  # 너무 약함 <8 N (파랑)
}


def classify_force(val: float) -> str:
    if val > 12.0:
        return 'high'
    if val < 8.0:
        return 'low'
    return 'ok'


class GazeboVisualUpdater:
    """8개 스레드로 병렬 visual_config 호출 (큐 밀림 제거)"""

    def __init__(self, logger):
        self.logger = logger
        self.visuals = {}
        self.dirty = set()  # 실제로 색이 바뀐 토막만 추적
        self.executor = ThreadPoolExecutor(max_workers=8)

    def discover_beads(self) -> bool:
        try:
            res = subprocess.run(
                [
                    'gz', 'service', '-s', '/world/empty/scene/info',
                    '--reqtype', 'gz.msgs.Empty',
                    '--reptype', 'gz.msgs.Scene',
                    '--timeout', '3000',
                    '--req', '',
                ],
                capture_output=True, text=True, timeout=5,
            )
            if res.returncode != 0 or not res.stdout:
                self.logger.warn('Gazebo scene/info 조회 실패')
                return False
        except Exception as e:
            self.logger.warn(f'gz service 호출 오류: {e}')
            return False

        found = {}
        stack = []
        depth = 0
        in_plate = False
        link_id, link_name = None, ''
        vis_id, vis_name = None, ''

        for raw_line in res.stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue

            open_m = re.match(r'^(\w+)\s*\{$', line)
            if open_m:
                block = open_m.group(1)
                depth += 1
                stack.append((block, depth))
                if block == 'model':
                    in_plate = False
                elif block == 'link' and in_plate:
                    link_id, link_name = None, ''
                elif block == 'visual' and in_plate:
                    vis_id, vis_name = None, ''
                continue

            if line == '}':
                if stack and stack[-1][1] == depth:
                    block, _ = stack.pop()
                    if block == 'visual' and in_plate and vis_name and vis_id is not None:
                        m = re.search(r'bead_line([12])_(\d+)', vis_name)
                        if m:
                            found[(int(m.group(1)), int(m.group(2)))] = (
                                vis_id, vis_name, link_id or 0, link_name
                            )
                    elif block == 'model':
                        in_plate = False
                depth = max(0, depth - 1)
                continue

            if not stack or stack[-1][1] != depth:
                continue
            cur_block = stack[-1][0]

            name_m = re.match(r'^name:\s*"([^"]+)"$', line)
            if name_m:
                val = name_m.group(1)
                if cur_block == 'model':
                    in_plate = (val == 'vertical_plate')
                elif cur_block == 'link' and in_plate:
                    link_name = val
                elif cur_block == 'visual' and in_plate:
                    vis_name = val
                continue

            id_m = re.match(r'^id:\s*(\d+)$', line)
            if id_m:
                val = int(id_m.group(1))
                if cur_block == 'link' and in_plate:
                    link_id = val
                elif cur_block == 'visual' and in_plate:
                    vis_id = val

        self.visuals = found
        self.logger.info(f'Gazebo 비드 비주얼 매핑 완료: {len(self.visuals)}/48개')
        return len(self.visuals) > 0

    def _apply_color(self, line_id: int, gz_idx: int, status: str):
        info = self.visuals.get((line_id, gz_idx))
        if info is None:
            return
        vis_id, vis_name, link_id, link_name = info
        r, g, b, em = COLOR_MAP[status]
        req = (
            f'id: {vis_id} '
            f'name: "{vis_name}" '
            f'parent_id: {link_id} '
            f'parent_name: "{link_name}" '
            f'material {{ '
            f'ambient {{ r: {r:.2f} g: {g:.2f} b: {b:.2f} a: 1.0 }} '
            f'diffuse {{ r: {r:.2f} g: {g:.2f} b: {b:.2f} a: 1.0 }} '
            f'specular {{ r: 0.2 g: 0.2 b: 0.2 a: 1.0 }} '
            f'emissive {{ r: {r*em:.2f} g: {g*em:.2f} b: {b*em:.2f} a: 1.0 }} '
            f'}}'
        )
        try:
            subprocess.run(
                [
                    'gz', 'service', '-s', '/world/empty/visual_config',
                    '--reqtype', 'gz.msgs.Visual',
                    '--reptype', 'gz.msgs.Boolean',
                    '--timeout', '500',
                    '--req', req,
                ],
                capture_output=True, text=True, timeout=2,
            )
        except Exception:
            pass

    def set_bead_color(self, line_id: int, seg_idx: int, status: str):
        gz_idx = (NUM_SEGMENTS - 1 - seg_idx) if REVERSE_BEAD_INDEX else seg_idx
        self.dirty.add((line_id, gz_idx))
        self.executor.submit(self._apply_color, line_id, gz_idx, status)

    def reset_dirty_and_wait(self):
        """색이 바뀐 토막만 병렬로 갈색 복원 후 완료까지 대기"""
        if not self.dirty:
            return
        targets = list(self.dirty)
        self.dirty.clear()
        futures = [
            self.executor.submit(self._apply_color, l_id, gz_idx, 'brown')
            for (l_id, gz_idx) in targets
        ]
        wait(futures, timeout=6.0)


class ExperimentManagerNode(Node):
    def __init__(self):
        super().__init__('experiment_dashboard')
        self.lock = threading.Lock()
        self.gz_visual = GazeboVisualUpdater(self.get_logger())

        # ROS 2 퍼블리셔 / 구독자 / 서비스 클라이언트
        self.start_pub = self.create_publisher(Empty, '/handler/start', 10)
        self.mode_pub = self.create_publisher(String, '/grinder/control_mode', 10)
        self.switch_cli = self.create_client(
            SwitchController, '/grinder/controller_manager/switch_controller'
        )

        self.force_sub = self.create_subscription(
            Float64, '/grinder/contact_force', self._on_force, 50
        )
        self.grind_state_sub = self.create_subscription(
            Float64MultiArray, '/grinder/grind_state', self._on_grind_state, 50
        )
        self.handler_done_sub = self.create_subscription(
            Empty, '/handler/done', self._on_handler_done, 10
        )

        # 상태 저장소
        self.latest_force = 0.0
        self.cur_line = 0
        self.cur_progress = 0.0
        self.cur_active = False
        self.cur_seg = -1
        self.seg_samples = {}  # (line, seg) -> [force, ...]
        self.colored_segs = set()
        self.live_colored = {}

        self.state = self._make_initial_state()
        self.get_logger().info('experiment_dashboard 준비됨 -> 브라우저에서 http://localhost:8080 열기')

    def _make_initial_state(self):
        return {
            'stage': 'IDLE',  # IDLE, FORCE_RUN, SWITCHING, POSITION_RUN, DONE
            'banner': '대기 중 — 시작 버튼을 누르면 [1차 힘 제어 → 2차 위치 제어] 비교가 자동 실행됩니다.',
            'mode': 'force',
            'active_controllers': {
                'holder_controller': True,
                'grinder_controller': True,
                'press_position': False,
                'force_controller': True,
            },
            'current_force': 0.0,
            'current_line': 0,
            'live_history': [],
            'segments': {
                '1': ['none'] * NUM_SEGMENTS,
                '2': ['none'] * NUM_SEGMENTS,
            },
            'results': {
                'force': {'line1': [], 'line2': [], 'segs1': ['none'] * NUM_SEGMENTS, 'segs2': ['none'] * NUM_SEGMENTS, 'ok': 0, 'min': 0.0, 'max': 0.0},
                'position': {'line1': [], 'line2': [], 'segs1': ['none'] * NUM_SEGMENTS, 'segs2': ['none'] * NUM_SEGMENTS, 'ok': 0, 'min': 0.0, 'max': 0.0},
            },
        }

    def start_full_experiment(self):
        threading.Thread(target=self._run_start_sequence, daemon=True).start()

    def _run_start_sequence(self):
        self.gz_visual.discover_beads()
        self.gz_visual.reset_dirty_and_wait()
        self._switch_controller(activate='force_controller', deactivate='press_position')

        with self.lock:
            self.state = self._make_initial_state()
            self.state['stage'] = 'FORCE_RUN'
            self.state['mode'] = 'force'
            self.state['banner'] = '1단계: 힘 제어기(force_controller) — 자국 높이가 달라도 10 N으로 고르게 누름'
            self.seg_samples.clear()
            self.colored_segs.clear()
            self.live_colored.clear()
            self.cur_seg = -1

        mode_msg = String()
        mode_msg.data = 'force'
        self.mode_pub.publish(mode_msg)
        time.sleep(0.5)
        self.start_pub.publish(Empty())
        self.get_logger().info('=== 1회차(힘 제어) 자동 시작 ===')

    def _switch_controller(self, activate: str, deactivate: str):
        if not self.switch_cli.wait_for_service(timeout_sec=3.0):
            self.get_logger().error('switch_controller 서비스를 찾을 수 없습니다.')
            return False
        req = SwitchController.Request()
        req.activate_controllers = [activate]
        req.deactivate_controllers = [deactivate]
        req.strictness = SwitchController.Request.BEST_EFFORT
        req.activate_asap = True
        req.timeout = Duration(sec=3, nanosec=0)

        done_evt = threading.Event()
        fut = self.switch_cli.call_async(req)
        fut.add_done_callback(lambda _: done_evt.set())
        done_evt.wait(timeout=4.0)
        ok = fut.done() and fut.result() is not None and fut.result().ok
        self.get_logger().info(f'컨트롤러 전환 ({deactivate} -> {activate}): {"성공" if ok else "확인필요"}')
        return ok

    def _finalize_segment(self, line_id: int, seg_idx: int):
        if line_id not in (1, 2) or not (0 <= seg_idx < NUM_SEGMENTS):
            return
        key = (line_id, seg_idx)
        if key in self.colored_segs:
            return
        samples = self.seg_samples.get(key, [])
        if not samples:
            return

        avg_f = sum(samples) / len(samples)
        status = classify_force(avg_f)

        self.colored_segs.add(key)
        self.state['segments'][str(line_id)][seg_idx] = status
        mode_key = self.state['mode']
        self.state['results'][mode_key][f'segs{line_id}'][seg_idx] = status
        if self.live_colored.get(key) != status:
            self.live_colored[key] = status
            self.gz_visual.set_bead_color(line_id, seg_idx, status)

    def _on_grind_state(self, msg: Float64MultiArray):
        if len(msg.data) < 3:
            return
        line_id = int(msg.data[0])
        progress = max(0.0, min(1.0, float(msg.data[1])))
        active = msg.data[2] > 0.5

        with self.lock:
            prev_active = self.cur_active
            prev_line = self.cur_line
            prev_seg = self.cur_seg

            # 연마 종료 시 마지막 토막 확정
            if prev_active and not active:
                if prev_seg >= 0:
                    self._finalize_segment(prev_line, prev_seg)
                self.cur_active = False
                self.cur_line = 0
                self.cur_seg = -1
                return

            # 새 줄 시작 시 라이브 그래프 초기화
            if active and (not prev_active or line_id != prev_line):
                self.state['live_history'] = []
                self.state['current_line'] = line_id

            self.cur_active = active
            self.cur_line = line_id
            self.cur_progress = progress

            if active and line_id in (1, 2):
                seg = min(NUM_SEGMENTS - 1, int(progress * NUM_SEGMENTS))
                if prev_seg >= 0 and prev_line == line_id and seg > prev_seg:
                    for s_i in range(prev_seg, seg):
                        self._finalize_segment(line_id, s_i)
                self.cur_seg = seg

    def _on_force(self, msg: Float64):
        f = float(msg.data)
        with self.lock:
            self.latest_force = f
            self.state['current_force'] = round(f, 2)
    
            if self.cur_active and self.cur_line in (1, 2):
                self.state['live_history'].append(round(f, 2))
                mode_key = self.state['mode']
                self.state['results'][mode_key][f'line{self.cur_line}'].append(round(f, 2))
    
                # line1_01 예압 정지 구간(progress == 0.0)을 지나 실제 이동 시작 후 토막 판정
                if self.cur_progress > 0.0 and self.cur_seg >= 0:
                    key = (self.cur_line, self.cur_seg)
                    samples = self.seg_samples.setdefault(key, [])
                    samples.append(f)
    
                    # 토막 진입 직후(샘플 2개 = 20ms) 즉시 색 변경
                    if len(samples) == 2 and key not in self.live_colored:
                        status = classify_force(sum(samples) / len(samples))
                        self.live_colored[key] = status
                        self.state['segments'][str(self.cur_line)][self.cur_seg] = status
                        self.gz_visual.set_bead_color(self.cur_line, self.cur_seg, status)

    def _compute_summary(self, mode_key: str):
        r = self.state['results'][mode_key]
        all_segs = r['segs1'] + r['segs2']
        r['ok'] = sum(1 for s in all_segs if s == 'ok')
        # 램프업/램프다운 구간(초기 15샘플)을 제외한 실제 연마 구간 min/max
        vals = [v for v in (r['line1'][15:] + r['line2'][15:]) if v > 0.1]
        if vals:
            r['min'] = round(min(vals), 1)
            r['max'] = round(max(vals), 1)

    def _on_handler_done(self, _msg: Empty):
        with self.lock:
            stage = self.state['stage']

        if stage == 'FORCE_RUN':
            with self.lock:
                self._compute_summary('force')
                self.state['stage'] = 'SWITCHING'
                self.state['banner'] = '전환 중: force_controller 끄고 → press_position(위치 제어기) 켜는 중...'
            threading.Thread(target=self._start_position_run, daemon=True).start()

        elif stage == 'POSITION_RUN':
            with self.lock:
                self._compute_summary('position')
                self.state['stage'] = 'DONE'
                self.state['banner'] = '비교 완료! 같은 용접 자국, 같은 로봇 — 제어기만 다름'
            self.get_logger().info('=== 1차(힘 제어) vs 2차(위치 제어) 전체 비교 완료 ===')

    def _start_position_run(self):
        time.sleep(1.5)
        self.gz_visual.reset_dirty_and_wait()
        self._switch_controller(activate='press_position', deactivate='force_controller')

        mode_msg = String()
        mode_msg.data = 'position'
        self.mode_pub.publish(mode_msg)

        with self.lock:
            self.state['stage'] = 'POSITION_RUN'
            self.state['mode'] = 'position'
            self.state['banner'] = '2단계 비교: 위치 제어기(press_position) — 높은 곳은 너무 세게, 낮은 곳은 너무 약하게 눌림'
            self.state['active_controllers']['force_controller'] = False
            self.state['active_controllers']['press_position'] = True
            self.state['live_history'] = []
            self.state['segments'] = {'1': ['none'] * NUM_SEGMENTS, '2': ['none'] * NUM_SEGMENTS}
            self.seg_samples.clear()
            self.colored_segs.clear()
            self.live_colored.clear()
            self.cur_seg = -1

        time.sleep(1.0)
        self.start_pub.publish(Empty())
        self.get_logger().info('=== 2회차(위치 제어 비교) 자동 시작 ===')

    def get_snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.state))


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8" />
<title>연마 로봇 힘 제어 vs 위치 제어 대시보드</title>
<style>
  * { box-sizing: border-box; font-family: 'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif; }
  body { margin: 0; padding: 16px; background: #f4f6f9; color: #1f2937; }
  .card { background: #fff; border-radius: 12px; padding: 16px; margin-bottom: 14px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); }
  .banner { font-size: 16px; font-weight: 700; display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .btn { background: #16a34a; color: #fff; border: none; border-radius: 8px; padding: 10px 18px; font-size: 14px; font-weight: 700; cursor: pointer; }
  .btn:hover { background: #15803d; }
  .title { font-size: 14px; font-weight: 700; color: #4b5563; margin-bottom: 10px; }
  .ctrl-row { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; font-size: 13px; }
  .badge { width: 150px; padding: 5px 10px; border-radius: 6px; font-weight: 700; text-align: center; color: #9ca3af; background: #f3f4f6; }
  .badge.blue { background: #2563eb; color: #fff; }
  .badge.green { background: #16a34a; color: #fff; }
  .badge.orange { background: #ea580c; color: #fff; }
  .force-head { display: flex; justify-content: space-between; align-items: baseline; }
  .force-val { font-size: 24px; font-weight: 800; }
  canvas { width: 100%; display: block; border-radius: 8px; background: #fafafa; }
  .seg-row { display: flex; align-items: center; gap: 8px; margin: 8px 0; }
  .seg-label { width: 52px; font-size: 13px; font-weight: 700; }
  .seg-bar { display: grid; grid-template-columns: repeat(24, 1fr); gap: 3px; flex: 1; }
  .seg { height: 22px; border-radius: 3px; background: #d1d5db; transition: background 0.15s; }
  .seg.ok { background: #22c55e; }
  .seg.high { background: #ef4444; }
  .seg.low { background: #3b82f6; }
  .legend { display: flex; gap: 16px; font-size: 12px; margin-top: 8px; color: #4b5563; }
  .dot { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: middle; }
  .compare { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  .stat { font-size: 13px; margin: 6px 0 10px; font-weight: 700; }
  .hidden { display: none; }
</style>
</head>
<body>
  <div class="card banner">
    <span id="banner">연결 중...</span>
    <button class="btn" onclick="startDemo()">▶ 1차·2차 비교 시작</button>
  </div>

  <div class="card">
    <div class="title">지금 켜진 제어기</div>
    <div class="ctrl-row"><span id="b_holder" class="badge blue">holder_controller</span><span>잡는 로봇 조인트 7개</span></div>
    <div class="ctrl-row"><span id="b_grinder" class="badge blue">grinder_controller</span><span>연마 로봇 조인트 7개</span></div>
    <div class="ctrl-row"><span id="b_pos" class="badge">press_position</span><span>누르는 조인트 : 길이로 누름</span></div>
    <div class="ctrl-row"><span id="b_force" class="badge green">force_controller</span><span>누르는 조인트 : 힘으로 누름 (직접 만듦)</span></div>
  </div>

  <div class="card">
    <div class="force-head">
      <div class="title">누르는 힘 (N) — 초록 띠 = 알맞은 힘 8~12 N</div>
      <div id="forceVal" class="force-val">0.0 N</div>
    </div>
    <canvas id="liveChart" width="700" height="210"></canvas>
  </div>

  <div class="card">
    <div class="title">용접 자국 한 토막마다 누른 힘 (총 48토막)</div>
    <div class="seg-row"><div class="seg-label">1번 줄</div><div id="seg1" class="seg-bar"></div></div>
    <div class="seg-row"><div class="seg-label">2번 줄</div><div id="seg2" class="seg-bar"></div></div>
    <div class="legend">
      <span><i class="dot" style="background:#22c55e"></i>알맞음 (8~12 N)</span>
      <span><i class="dot" style="background:#ef4444"></i>너무 셈 (&gt;12 N)</span>
      <span><i class="dot" style="background:#3b82f6"></i>너무 약함 (&lt;8 N)</span>
    </div>
  </div>

  <div id="compareBox" class="card hidden">
    <div class="title">최종 비교 — 같은 용접 자국, 같은 로봇, 제어기만 다름</div>
    <div class="compare">
      <div>
        <div style="font-weight:800; color:#15803d;">힘 제어기 (직접 만듦)</div>
        <div id="statForce" class="stat"></div>
        <div style="font-size:12px;">1번 줄</div>
        <canvas id="cmpF1" width="340" height="110"></canvas>
        <div style="font-size:12px; margin-top:6px;">2번 줄</div>
        <canvas id="cmpF2" width="340" height="110"></canvas>
      </div>
      <div>
        <div style="font-weight:800; color:#c2410c;">위치 제어기 (press_position)</div>
        <div id="statPos" class="stat"></div>
        <div style="font-size:12px;">1번 줄</div>
        <canvas id="cmpP1" width="340" height="110"></canvas>
        <div style="font-size:12px; margin-top:6px;">2번 줄</div>
        <canvas id="cmpP2" width="340" height="110"></canvas>
      </div>
    </div>
  </div>

<script>
function initSegs(id) {
  const el = document.getElementById(id);
  el.innerHTML = '';
  for (let i = 0; i < 24; i++) {
    const d = document.createElement('div');
    d.className = 'seg';
    el.appendChild(d);
  }
}
initSegs('seg1'); initSegs('seg2');

function drawChart(canvasId, data, strokeColor) {
  const c = document.getElementById(canvasId);
  const ctx = c.getContext('2d');
  const w = c.width, h = c.height;
  const padL = 32, padR = 10, padT = 12, padB = 14;
  const pw = w - padL - padR, ph = h - padT - padB;
  const yOf = v => padT + ph * (1 - Math.max(0, Math.min(16, v)) / 16);

  ctx.clearRect(0, 0, w, h);
  // 8~12 N 초록 띠
  ctx.fillStyle = 'rgba(34, 197, 94, 0.16)';
  ctx.fillRect(padL, yOf(12), pw, yOf(8) - yOf(12));

  // 눈금선
  ctx.strokeStyle = '#e5e7eb';
  ctx.fillStyle = '#6b7280';
  ctx.font = '11px sans-serif';
  [0, 5, 10, 15].forEach(v => {
    const y = yOf(v);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
    ctx.fillText(String(v), 6, y + 4);
  });

  if (!data || data.length < 2) return;
  ctx.strokeStyle = strokeColor;
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  const maxPts = Math.max(data.length, 300);
  data.forEach((v, idx) => {
    const x = padL + (idx / (maxPts - 1)) * pw;
    const y = yOf(v);
    if (idx === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

async function startDemo() {
  await fetch('/api/start', { method: 'POST' });
}

async function poll() {
  try {
    const res = await fetch('/api/state');
    const st = await res.json();
    document.getElementById('banner').textContent = st.banner;
    document.getElementById('b_pos').className = 'badge' + (st.active_controllers.press_position ? ' orange' : '');
    document.getElementById('b_force').className = 'badge' + (st.active_controllers.force_controller ? ' green' : '');

    const fv = document.getElementById('forceVal');
    fv.textContent = st.current_force.toFixed(1) + ' N';
    fv.style.color = st.mode === 'force' ? '#15803d' : '#c2410c';

    drawChart('liveChart', st.live_history, st.mode === 'force' ? '#15803d' : '#d97706');

    ['1', '2'].forEach(line => {
      const cells = document.getElementById('seg' + line).children;
      st.segments[line].forEach((cls, i) => {
        cells[i].className = 'seg' + (cls !== 'none' ? ' ' + cls : '');
      });
    });

    const cmp = document.getElementById('compareBox');
    if (st.stage === 'DONE') {
      cmp.classList.remove('hidden');
      const rf = st.results.force, rp = st.results.position;
      document.getElementById('statForce').textContent = `누른 힘 ${rf.min}~${rf.max} N  |  알맞게 갈린 토막 ${rf.ok}/48`;
      document.getElementById('statPos').textContent = `누른 힘 ${rp.min}~${rp.max} N  |  알맞게 갈린 토막 ${rp.ok}/48`;
      drawChart('cmpF1', rf.line1, '#15803d');
      drawChart('cmpF2', rf.line2, '#15803d');
      drawChart('cmpP1', rp.line1, '#d97706');
      drawChart('cmpP2', rp.line2, '#d97706');
    } else {
      cmp.classList.add('hidden');
    }
  } catch (e) {}
  setTimeout(poll, 120);
}
poll();
</script>
</body>
</html>
"""


def start_http_server(node: ExperimentManagerNode):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == '/api/state':
                body = json.dumps(node.get_snapshot()).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(body)
            else:
                body = DASHBOARD_HTML.encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.end_headers()
                self.wfile.write(body)

        def do_POST(self):
            if self.path == '/api/start':
                node.start_full_experiment()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('0.0.0.0', PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()


def main():
    rclpy.init()
    node = ExperimentManagerNode()
    start_http_server(node)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()