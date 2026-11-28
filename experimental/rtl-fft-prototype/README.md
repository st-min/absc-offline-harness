# ABSC Experimental RTL + Radix-2 FFT Prototype (2025.12.02)

- **보존 맥락**: 팀 최종 제출본(`04db096`)과 별도로, 프로젝트 진행 중(2025-12-02) 본인 로컬 브랜치(`01aecce` + 작업본)에서 확장 구현한 **RTL(Round-Trip Latency) 레이턴시 예산 제어형 `AbscController` 및 Radix-2 FFT `DspOps`** 프로토타입입니다.
- **최종본(`../../src/`)과의 핵심 차이**:
  - `src/absc_controller.{hpp,cpp}` (312L): `AbscSwitchReason` 5종(`FAST_UP_UNDERRUN`, `STEP_UP_OVERLOAD`, `STEP_DOWN_UNDERLOAD`, `CRITICAL_AT_MAX`), `targetLatencyMs`/`maxLatencyMs` 기반 RTL 레이턴시 예산 계산(`estimateRoundTripLatencyMs`)
  - `src/dsp_ops.{hpp,cpp}` (253L): 채널별 HPF/LPF 필터, 입출력 게인, soft-clip, Radix-2 FFT 스펙트럴 스테이지, 주기적 스파이크 부하 스케줄
- **설계 진화 연결**: 이 프로토타입의 RTL 레이턴시 예산 및 긴급 상향 제어 구조는 이후 캡스톤 프로젝트(`LiveNoiseGuard`)의 실시간 JUCE 컨트롤러(`AbscControllerRT.h`) 실험으로 이어졌습니다.
- **빌드 검증**: `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j` 로컬 클린 빌드 검증 완료(`absc_offline` 생성).
