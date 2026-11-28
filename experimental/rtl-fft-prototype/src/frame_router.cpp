#include "frame_router.hpp"
#include <algorithm>
#include <cstring>

FrameRouter::FrameRouter(int sampleRate, int channels)
    : sr_(sampleRate), ch_(channels)
{
    blockIn_.resize(internalBlock_ * ch_);
    blockOut_.resize(internalBlock_ * ch_);
}

void FrameRouter::setInternalBlockSize(int n) {
    if (n <= 0) return;
    internalBlock_ = n;
    blockIn_.assign(internalBlock_ * ch_, 0.0f);
    blockOut_.assign(internalBlock_ * ch_, 0.0f);
}


void FrameRouter::pushInput(const float* interleaved, size_t frames) {
    size_t old = inRing_.size();
    inRing_.resize(old + frames * ch_);
    std::memcpy(inRing_.data() + old, interleaved, frames * ch_ * sizeof(float));
    inSize_ += frames;
}

bool FrameRouter::processPendingBlocks(DspOps& dsp, long long /*globalFrameIndex*/)
{
    bool didWork = false;

    // inRing_ 안에 충분한 프레임이 쌓여 있으면 내부 블록 단위로 DSP 수행
    while (inSize_ >= static_cast<size_t>(internalBlock_)) {
        const size_t framesToProcess = static_cast<size_t>(internalBlock_);
        const size_t samples         = framesToProcess * static_cast<size_t>(ch_);

        // 1) inRing_ → blockIn_ 복사
        std::memcpy(blockIn_.data(), inRing_.data(),
                    samples * sizeof(float));

        // 2) inRing_에서 소비한 만큼 당겨오기 (간단 memmove 링버퍼)
        if (inRing_.size() > samples) {
            std::memmove(inRing_.data(),
                         inRing_.data() + samples,
                         (inRing_.size() - samples) * sizeof(float));
        }
        inRing_.resize(inRing_.size() - samples);
        inSize_ -= framesToProcess;

        // 3) DSP 수행 (processedFrames_를 globalFrameIndex로 사용)
        dsp.processBlock(blockIn_.data(),
                         blockOut_.data(),
                         internalBlock_,
                         processedFrames_);
        processedFrames_ += internalBlock_;
        didWork = true;

        // 4) outRing_에 결과 push
        writeToOutRing(blockOut_.data(), framesToProcess);
    }

    return didWork;
}


void FrameRouter::pullOutput(float* interleaved, size_t frames) {
    size_t got = readFromOutRing(interleaved, frames);
    if (got < frames) {
        size_t remain = frames - got;
        if (got > 0) {
            float* last = interleaved + (got - 1) * ch_;
            for (size_t i = 0; i < remain; ++i) {
                std::memcpy(interleaved + (got + i) * ch_, last, ch_ * sizeof(float));
            }
        } else {
            std::memset(interleaved, 0, frames * ch_ * sizeof(float));
        }
    }
}

void FrameRouter::writeToOutRing(const float* src, size_t frames) {
    size_t old = outRing_.size();
    outRing_.resize(old + frames * ch_);
    std::memcpy(outRing_.data() + old, src, frames * ch_ * sizeof(float));
    outSize_ += frames;
}

size_t FrameRouter::readFromOutRing(float* dst, size_t frames) {
    size_t avail = std::min(outSize_, frames);
    if (avail > 0) {
        std::memcpy(dst, outRing_.data(), avail * ch_ * sizeof(float));
        size_t consume = avail * ch_;
        if (outRing_.size() > consume) {
            std::memmove(outRing_.data(),
                         outRing_.data() + consume,
                         (outRing_.size() - consume) * sizeof(float));
        }
        outRing_.resize(outRing_.size() - consume);
        outSize_ -= avail;
    }
    return avail;
}
