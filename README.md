# ABSC Offline Harness (`absc-offline-harness`)

- **수행 시기(YYYY.MM)**: 2025.11 ~ 2025.12
- **출처/맥락**: 서울과학기술대학교 4학년 1학기(`2025_4_1`) `빅데이터처리` 4인 팀 프로젝트(`2025-BDP-team-project/BDP-team-project`, 최종 정본 커밋 `04db096`) — 개인 캡스톤1(`LiveNoiseGuard`) 실시간 오디오 처리 최적화 연구에서 출발해 팀 프로젝트로 확장 *(팀원 전원 사전 GitHub 공개 동의 완료)*
- **한 줄 요약**: 실시간 오디오 스트림의 CPU 부하 변동에 맞춰 내부 처리 블록 크기(`[128, 256, 512]`)를 히스테리시스·쿨다운 방식으로 동적 제어하고, 고정 블록(Fixed 256/512) 및 Lock-free 멀티코어 병렬화 성능까지 비교 계측하는 C++17/Python 오프라인 하네스
- **기술 스택**: C++17, CMake, `libsndfile` (`pkg-config`), `std::atomic` (Lock-free Ring Buffer), `std::thread`, Python 3 (`pandas`, `matplotlib`)
- **주요 구조 및 실행 방법**: `src/`(최종 `04db096` C++17 소스 14파일), `scripts/`(`experiments.py`, `experiments_analysis.py`), `assets/audio/`(체험용 경량 WAV 2종, 총 2.1 MB), `assets/figures/`(최종 보고서 핵심 그래프 7종), `experimental/rtl-fft-prototype/`(개인 RTL+FFT 확장본). macOS Apple Silicon에서 `cmake` 릴리즈 빌드 및 `./absc_offline assets/audio/telephone.wav` 실행 **로컬 검증 완료**

---

## 1. 프로젝트 배경 및 문제 정의

실시간 오디오 처리에서 입력 버퍼(블록) 크기는 **지연 시간(Latency)** 과 **시스템 안정성(Stability)** 사이의 직접적인 트레이드오프를 형성합니다.

- **작은 고정 블록(예: 128~256 frames)**: 낮은 지연 시간을 제공하지만, 순간적인 CPU 부하 스파이크(Spike)에 취약하여 데드라인 초과 시 오디오 끊김(**Underrun / Dropout**)이 빈번하게 발생합니다.
- **큰 고정 블록(예: 512 frames 이상)**: 높은 안정성을 확보하지만, 부하가 낮은 평상시에도 불필요하게 긴 지연 시간이 누적되어 실시간 상호작용에 불리합니다.

본 프로젝트는 시스템 부하를 실시간으로 계측해 **"평상시에는 저지연을 유지하고, 고부하 위기 상황에서는 블록을 확장해 드롭아웃을 방어하는" 적응형 블록 크기 제어(Adaptive Block Size Control, ABSC)** 알고리즘을 공정한 오프라인 하네스로 구현·검증하고, 나아가 **Lock-free 링버퍼 및 멀티코어 병렬화**가 실시간 오디오 ABSC에서 실질적 이득을 주는지까지 실험적으로 검증하는 것을 목표로 했습니다.

> **빅데이터 스트리밍 관점의 의의**: 오디오 스트림의 처리 Granularity(블록 크기)를 부하에 따라 동적으로 조절해 지연과 처리 안정성의 균형점을 찾는 구조는 분산 스트림 처리 시스템의 Load Balancing 및 Adaptive Micro-batch Scheduling과 동일한 문제 구조를 가집니다.

---

## 2. 팀원 구성 및 본인 역할 (My Role / Contribution)

- **팀 구성**: 4인 팀 프로젝트 (`2025-BDP-team-project/BDP-team-project`)
- **Git 커밋 이력 기준 확인된 본인 기여**:
  - 프로젝트 기획·초기 오프라인 하네스 베이스라인 구축(`399a013`, `8146563`), `FileSource`/`FileSink`/`FrameRouter`/`Metrics` 파이프라인 및 초기 `AbscController`·시뮬레이션 코드 작성(`89180e4`)
  - RTL 레이턴시 예산 모델 기반 `AbscController` + Radix-2 FFT `DspOps` 심화 프로토타입 설계·구현([`experimental/rtl-fft-prototype/`](experimental/rtl-fft-prototype/README.md), 이후 개인 캡스톤 `LiveNoiseGuard`의 `AbscControllerRT`로 연결)
- **팀원 병합 기여 (`04db096` 최종본)**: `fixed 128/512`·`ABSC Locked to 512` 모드, `scripts/experiments_analysis.py`, 멀티스레드 DSP 옵션(PR #2), `std::atomic` 기반 `LockFreeRing` 프레임 라우터(PR #3)
- **보고서 작성·발표 세부 분담**: `미확인 — 직접 기입 필요`

---

## 3. 이론적 배경 및 아키텍처·알고리즘 설계 의도

### 전체 처리 파이프라인

```mermaid
flowchart LR
    A["WAV Input\n(FileSource / libsndfile)"] --> B["FrameRouter\n(LockFreeRing Input FIFO)"]
    B --> C["DspOps\n(1-pole Filter + Time-based Load\n/ Multi-thread Option)"]
    C --> D["FrameRouter\n(LockFreeRing Output FIFO)"]
    D --> E["WAV Output\n(FileSink, Underrun -> Silence)"]
    C --> F["Metrics Logger\n(cb_ms, underrun, block_size -> CSV)"]
    F --> G["AbscController\n(Sliding Window Mean +\nHysteresis & Cooldown)"]
    G -->|"Next Block Size\n{128, 256, 512}"| B
```

### 핵심 설계 4가지

1. **호스트-내부 블록 분리 및 Lock-free 라우팅 (`src/frame_router.{hpp,cpp}`)**:
   - 호스트 콜백 크기(`hostFrames`, 기본 256)와 내부 DSP 처리 블록 크기(`internalBlock_`)를 분리합니다.
   - `std::atomic` 기반 `LockFreeRing` SPSC 링버퍼(2의 거듭제곱 크기 + 비트마스크 인덱싱)를 적용해 락 경합 없이 입출력 프레임을 중계합니다.
2. **슬라이딩 윈도우 + 히스테리시스 + 쿨다운 제어 (`src/absc_controller.{hpp,cpp}`)**:
   - 최근 `historySize_ = 50`회 콜백 처리 시간(`cb_ms`)의 이동 평균(`cbMean_`)을 계산해 단일 스파이크에 의한 오작동을 완화합니다.
   - 데드라인($T_{\text{deadline}} = \frac{\text{blockSize}}{f_s} \times 1000\text{ ms}$) 대비 이중 임계값(**Scale-up: `upperThreshold_ = 0.30`**, **Scale-down: `lowerThreshold_ = 0.15`**)을 두어 경계 핑퐁 현상을 억제합니다.
   - 블록 전환 후 일정 프레임(`cooldownFrames_`, 48 kHz 기준 200 ms) 동안 추가 전환을 보류하여 안정성을 보장합니다.
3. **통제된 Time-based Sine Wave 부하 및 청각적 검증 (`src/dsp_ops.{hpp,cpp}`, `src/main.cpp`)**:
   - 하드웨어 CPU 성능 차이에 따른 왜곡을 제거하기 위해, 전체 파일 진행률에 따라 **0.5 ms(최저) ~ 8.5 ms(최고)** 사이를 사인파(Sine Wave)로 왕복하는 정밀 Busy-wait 부하를 주입합니다.
   - `Fixed 256`의 데드라인(5.33 ms @ 48 kHz)을 의도적으로 초과시켜, 데드라인 미스(`cb_ms > 0.95 * deadline`) 발생 시 출력 버퍼를 0(Silence)으로 채우는 **강제 묵음(Audio Dropout)** 으로 수치와 청감 결과를 동시에 검증합니다.
4. **3종 모드 일괄 비교 + 병렬화 실험 (`workerThreads`, `simulateLoad`)**:
   - 단일 실행으로 `Fixed (Baseline)`, `Adaptive (ABSC)`, `Adaptive (ABSC Locked to 512)` 3개 CSV를 동시에 생성하며, CLI 인자로 스레드 수(`Threads`)와 부하 주입 여부(`SimulateLoad`)를 제어해 멀티코어 병렬화 효과를 독립 평가합니다.

---

## 4. 빌드 및 실행 방법 (Clone-Build-Run)

### 의존성
- C++17 컴파일러 (`clang++`, `g++`, MSVC)
- `CMake >= 3.15`, `pkg-config`, `libsndfile`
- (선택, 그래프 생성용) Python 3 + `pandas`, `matplotlib`

### macOS (Homebrew) 빌드 — *로컬 검증 완료*
```bash
brew install cmake libsndfile pkg-config

cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j4
```

### Ubuntu / Debian 빌드 *(로컬 재검증 `미확인`)*
```bash
sudo apt update && sudo apt install -y build-essential cmake pkg-config libsndfile1-dev
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
```

### 즉시 체험 실행 (동봉 경량 샘플 WAV) — *로컬 검증 완료*
대용량 75 MB 출력 WAV는 제외하고, 즉시 실행용 경량 샘플 2종(`assets/audio/telephone.wav` 936 KB, `assets/audio/piano.wav` 1.18 MB)을 동봉했습니다.

```bash
cd build

# 기본 실행 (Host=256, InitialBlock=256, Overlap=0.5, Threads=1, SimulateLoad=1)
./absc_offline ../assets/audio/telephone.wav

# 커스텀 인자: ./absc_offline <input.wav> [HostFrames] [InternalBlock] [Overlap] [Threads] [SimulateLoad]
# 예: 무부하 2-스레드 Lock-free 병렬 DSP 비교
./absc_offline ../assets/audio/piano.wav 256 256 0.5 2 0
```

실행이 끝나면 작업 디렉터리(`build/`)에 아래 산출물이 생성됩니다:
- `metrics_fixed_high_load.csv`, `metrics_adaptive.csv`, `metrics_adaptive_512.csv`
- `<sample>_256_fixed.wav`, `<sample>_256_adaptive.wav`, `<sample>_256_adaptive_locked.wav`

### 결과 그래프 생성 *(Python AST 검증 완료; 그래프 재실행은 `pandas`/`matplotlib` 환경 필요)*
```bash
cd build
python3 ../scripts/experiments.py
python3 ../scripts/experiments_analysis.py
```

---

## 5. 실험 결과 요약 및 시각 자료

### 5-1. Fixed 256 vs Adaptive (ABSC) 고부하(0.5 ~ 8.5 ms Sine Wave) 비교

| 평가 관점 | Fixed 256 (Baseline) | Adaptive (ABSC `[128-256-512]`) | 해석 |
| :--- | :--- | :--- | :--- |
| **처리 시간 (`cb_ms`)** | 주기적으로 5.3 ms 데드라인 초과 (최대 ~9 ms, 분포 폭 큼) | 블록 확장으로 전 구간 4.5 ms 이하 안정 유지 | 부하 변동에 대한 분산·최댓값 대폭 억제 |
| **생존 여유 (`Safety Margin`)** | 음수 구간(`-4 ~ 0 ms`, 데드라인 위반) 다수 발생 | 대부분 양수 구간 유지, 최대 10 ms 이상 여유 확보 | 실시간 치명적 위반 회피 |
| **누적 드롭아웃 (`Dropouts`)** | **5,919 프레임** | **2,961 프레임** (**약 49.9% 감소**) | 동일 고부하에서 오디오 붕괴 절반 수준 경감 |
| **Fixed 512 대비 비교** | *(Fixed 512)* 안정성은 유사하나 무부하 구간에서도 상시 고지연 | 무부하 시 `128/256`으로 복귀해 저지연·안정성 균형 달성 | 실시간 상호작용성과 안정성의 최적 절충 |

![ABSC 블록 크기 동적 전환](./assets/figures/block_size_adaptation.png)
*그림 1. Sine Wave 부하 주기에 따라 내부 블록 크기가 `128 ↔ 256 ↔ 512`로 단계 전환되는 동적 적응 거동.*

![처리 시간 비교: Fixed vs Adaptive](./assets/figures/processing_time_comparison.png)
*그림 2. Fixed 256(분홍)의 주기적 5.3 ms 데드라인 초과 대비 ABSC(파랑)의 처리 시간 안정화.*

![CPU 부하 분포 Box Plot](./assets/figures/cpu_load_boxplot.png)
*그림 3. Fixed Mode와 Adaptive Mode의 콜백 처리 시간 분포(Box Plot) 비교.*

![시스템 생존 여유 Safety Margin 분포](./assets/figures/safety_margin_distribution.png)
*그림 4. `Safety Margin = Deadline - Processing Time` 분포. Fixed는 음수(붕괴) 구간이 넓으나 Adaptive는 양수(생존) 구간에 집중.*

![누적 드롭아웃 비교](./assets/figures/cumulative_failures_comparison.png)
*그림 5. 누적 드롭아웃(Failures) 비교 — Fixed 5,919건 → Adaptive 2,961건(약 49.9% 감소).*

---

### 5-2. Lock-free 멀티코어 병렬화 실험 (중요한 부정적 결과 / Engineering Insight)

오디오 스트림의 엄격한 시간 순서 보장을 유지하면서 병렬화로 성능을 높일 수 있는지 검증하기 위해 `LockFreeRing` 기반 싱글코어(1스레드) vs 듀얼코어(2스레드) 실험을 수행했습니다.

- **고부하 병렬화**: 순서 보장을 풀고 분할 실행해도 코어 분산 오버헤드로 언더런이 지배적이어서 조기 중단.
- **무부하 Lock-free 싱글코어 vs 듀얼코어**:
  - 싱글코어: Fixed·Adaptive 모두 **0 드롭아웃**, 처리 시간 매우 낮고 일정.
  - 듀얼코어: 스레드 동기화·캐시 경합 오버헤드로 Adaptive가 평균 ~1.3 ms(드롭아웃 **34건**)까지 악화되어, 오히려 같은 환경의 Fixed(평균 ~0.6 ms, 드롭아웃 **26건**)보다 불리함.
- **결론**: 시간 순서 보존이 필수인 소규모 실시간 오디오 블록 제어(ABSC)에서는 **멀티코어 병렬화보다 싱글코어 기반 동적 블록 제어**가 구조적으로 압도적 우위를 가짐을 실증했습니다.

![Lock-free 듀얼코어 처리 시간](./assets/figures/lockfree_dualcore_processing_time.png)
*그림 6. Lock-free 듀얼코어 환경에서의 처리 시간 — 병렬화 오버헤드로 Adaptive가 Fixed 대비 오히려 지연 증가.*

![Lock-free 듀얼코어 누적 실패](./assets/figures/lockfree_dualcore_failures.png)
*그림 7. Lock-free 듀얼코어 환경 누적 드롭아웃 — Adaptive 34건 vs Fixed 26건(싱글코어 0건 대비 성능 악화 실증).*

---

## 6. 저장소 구조

```text
absc-offline-harness/
├── CMakeLists.txt
├── README.md
├── .gitignore
├── src/
│   ├── main.cpp                         # 3모드 일괄 실험 러너 (Fixed / Adaptive / Locked-512)
│   ├── absc_controller.{hpp,cpp}        # 슬라이딩 윈도우 + 히스테리시스 + 쿨다운 제어기
│   ├── frame_router.{hpp,cpp}           # std::atomic LockFreeRing 기반 입출력 프레임 라우터
│   ├── dsp_ops.{hpp,cpp}                # 1-pole 필터 + Time-based Sine Load + 멀티스레드 DSP
│   ├── file_source.{hpp,cpp}            # libsndfile WAV 입력
│   ├── file_sink.{hpp,cpp}              # libsndfile WAV 출력 (언더런 시 묵음 마킹)
│   └── metrics.{hpp,cpp}                # frame_index, cb_ms, underrun, block_size CSV 로거
├── scripts/
│   ├── experiments.py                   # 처리시간·블록크기·누적실패 3종 그래프 생성
│   └── experiments_analysis.py          # Box Plot·Safety Margin·블록 사용률 분석 그래프 생성
├── assets/
│   ├── audio/                           # 즉시 체험용 경량 WAV 샘플 (telephone.wav, piano.wav)
│   └── figures/                         # 최종 보고서 검증 그래프 7종
├── docs/experiments/                    # fixed512 / street 시나리오별 원본 실험 CSV·그래프 아카이브
└── experimental/rtl-fft-prototype/      # 개인 확장 프로토타입 (RTL 레이턴시 예산 + Radix-2 FFT)
```

---

## 7. 한계점 및 후속 맥락

- **부하 모델 한계**: 본 하네스는 CPU 사양 독립적 정책 평가를 위해 Time-based Busy-wait 부하를 사용했으며, 실제 복잡한 DSP(스펙트럴 연산·노이즈 감쇠 등)의 연산 패턴과는 차이가 있습니다.
- **캡스톤 연장 및 폐기 이력**: 본 연구의 RTL 확장 프로토타입은 이후 개인 캡스톤 프로젝트(`LiveNoiseGuard`)의 실시간 JUCE 모듈(`AbscControllerRT`)로 이식 실험되었으나, 라이브 퍼포먼스 어시스턴트(Tail-safe 표현 보존 중심) 방향 전환에 따라 캡스톤 제품 경로에서는 deprecated 처리되고 본 저장소에 독립 연구 아카이브로 보존되었습니다.
