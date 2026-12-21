// One DATV station out of a wide capture, using the DVB-S/S2 receiver of OnAir (vendor/OnAir-SDR, GPL-3.0-or-later).
//
//   raw samples (int16 I,Q) on stdin  ->  transport stream on stdout, status lines on stderr
//   decoder.exe INPUT_RATE OFFSET_HZ SYMBOL_RATE [--file]
//
// --file: the input is a recording, so wait for the receiver instead of dropping samples.
#include "dect2/dvbs/dvbs_rx.h"
#include "dect2/engine/channelizer.h"
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <io.h>
#include <vector>

using namespace dect2;

int main(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr, "decoder INPUT_RATE OFFSET_HZ SYMBOL_RATE [--file]\n");
        return 2;
    }
    const double inRate = std::atof(argv[1]), offset = std::atof(argv[2]), symbolRate = std::atof(argv[3]);
    const bool fromFile = argc > 4 && !std::strcmp(argv[4], "--file");
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);

    // cut the station out of the wide capture. As OnAir does it: 3.2 samples per symbol, but never below 2 million
    // per second (below that the receiver refuses to work)
    const double channelRate = std::min(inRate, std::max(symbolRate * 3.2, 2e6));
    ChannelFilter filter;
    if (!filter.configure(inRate, offset, channelRate)) {
        std::fprintf(stderr, "the station does not fit into the capture\n");
        return 1;
    }
    DvbsReceiver receiver;
    receiver.setPacketCallback([](const uint8_t* packets, size_t n, double) {
        std::fwrite(packets, 188, n, stdout);
        std::fflush(stdout);
    });
    receiver.configure(channelRate);
    receiver.setSymbolRate(symbolRate);
    receiver.setComputeMode(0);
    receiver.setBlocking(fromFile);
    if (!receiver.ready()) {
        std::fprintf(stderr, "the receiver cannot work at this sample rate\n");
        return 1;
    }

    std::vector<int16_t> raw(2 * 65536);
    std::vector<cf32> wide, narrow;
    DvbsTelemetry status;
    uint64_t seen = 0;
    auto lastReport = std::chrono::steady_clock::now();
    size_t count;
    while ((count = std::fread(raw.data(), 4, raw.size() / 2, stdin)) > 0) {
        wide.resize(count);
        for (size_t i = 0; i < count; i++)
            wide[i] = cf32(raw[2 * i] / 2048.0f, raw[2 * i + 1] / 2048.0f);  // the radio gives 12 bits
        narrow.clear();
        filter.process(wide.data(), wide.size(), narrow);
        if (!narrow.empty()) receiver.feed(narrow.data(), narrow.size());

        const auto now = std::chrono::steady_clock::now();
        if (now - lastReport > std::chrono::seconds(1) && receiver.telemetry(status, seen)) {
            seen = status.seq;
            lastReport = now;
            std::fprintf(stderr, "STATE %d MER %.1f %s %s ok %llu bad %llu\n", status.state, status.merDb,
                         status.modulationName.c_str(), status.codeRate.c_str(),
                         (unsigned long long)status.blocksOk, (unsigned long long)status.blocksBad);
        }
    }
    receiver.flush();
    if (receiver.telemetry(status, 0))
        std::fprintf(stderr, "END state %d MER %.1f %s %s ok %llu bad %llu\n", status.state, status.merDb,
                     status.modulationName.c_str(), status.codeRate.c_str(),
                     (unsigned long long)status.blocksOk, (unsigned long long)status.blocksBad);
    return 0;
}

// OnAir's signal generator asks for a test programme (it needs FFmpeg). This program only receives: an empty one will do.
#include "dect2/tv/demo_ts.h"
namespace dect2 {
std::function<void(uint8_t*)> demoTsSource(double) { return [](uint8_t* packet) { std::memset(packet, 0xFF, 188); }; }
}
// no graphics processor in this build (missing from OnAir's stand-in file)
#include "dect2/dsp/gpu_ldpc.h"
namespace dect2 {
size_t GpuLdpc::dedicatedMemoryMb() const { return 0; }
}
