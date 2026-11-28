#pragma once
#include <vector>
#include "dsp_ops.hpp"

class FrameRouter {
public:
    FrameRouter(int sampleRate, int channels);
    void setInternalBlockSize(int n);
     // 현재 실험 하네스에서는 overlap을 사용하지 않음
    inline void setOverlap(float ov) { (void)ov; }
    int  currentBlockSize() const { return internalBlock_; }
    void pushInput(const float* interleaved, size_t frames);
    // 최소 1번 이상 DSP를 돌렸으면 true, 아니면 false
    bool processPendingBlocks(DspOps& dsp, long long globalFrameIndex);
    void pullOutput(float* interleaved, size_t frames);
private:
    int sr_, ch_;
    int internalBlock_ = 256;
    float overlap_ = 0.5f;
    std::vector<float> inRing_, outRing_, blockIn_, blockOut_;
    long long processedFrames_ = 0; // tracks absolute frame index of DSP input
    size_t inSize_ = 0, outSize_ = 0;
    void writeToOutRing(const float* src, size_t frames);
    size_t readFromOutRing(float* dst, size_t frames);
};
