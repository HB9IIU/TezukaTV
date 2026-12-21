// The borrowed part: LDPC + BCH repair (from the dect2 library in SDR-Tiouner).
// repair.exe soft.bin out.ts      soft.bin = 64800 float32 per frame (positive means 0)
#include "dect2/dvbs_s2.h"
#include "dect2/ldpc.h"
#include <cstdio>
#include <vector>

using namespace dect2;
using namespace dect2::dvbs;

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    FILE* in = std::fopen(argv[1], "rb");
    FILE* out = std::fopen(argv[2], "wb");
    if (!in || !out) return 2;
    const int rate = 7;  // 4/5 in the order 1/4 1/3 2/5 1/2 3/5 2/3 3/4 4/5 ...
    std::vector<float> soft(64800);
    std::vector<uint8_t> hard, bb, stream;
    bool aligned = false;
    int frame = 0, packets = 0;
    while (std::fread(soft.data(), sizeof(float), soft.size(), in) == soft.size()) {
        ++frame;
        int rounds = 0;
        const bool good = s2Ldpc(rate, false).decodeFast(soft, 50, hard, &rounds);
        const int fixed = good ? s2BchDecode(hard.data(), rate, false, bb) : -1;
        if (fixed < 0) {
            std::printf("frame %d: REPAIR FAILED\n", frame);
            aligned = false;
            stream.clear();
            continue;
        }
        s2BbScramble(bb.data(), (int)bb.size());
        S2BbHeader h;
        if (!s2ParseBbHeader(bb.data(), h)) {
            std::printf("frame %d: repaired, but its inner header is wrong\n", frame);
            aligned = false;
            stream.clear();
            continue;
        }
        if (frame % 50 == 1) std::printf("frame %d: repaired in %d rounds, %d bytes of video data\n", frame, rounds, h.dfl / 8);
        std::vector<uint8_t> data(h.dfl / 8, 0);
        for (size_t i = 0; i < data.size() * 8; ++i) data[i / 8] = (uint8_t)(data[i / 8] << 1 | bb[80 + i]);
        // packets run across frames: at the first good frame start at the first whole packet
        const size_t skip = aligned ? 0 : (size_t)h.syncd / 8;
        if (skip >= data.size()) continue;  // no packet starts in this frame
        aligned = true;
        stream.insert(stream.end(), data.begin() + skip, data.end());
        size_t at = 0;
        for (; at + 188 <= stream.size(); at += 188, ++packets) {
            stream[at] = 0x47;  // every video packet starts with this byte
            std::fwrite(&stream[at], 1, 188, out);
        }
        stream.erase(stream.begin(), stream.begin() + at);
    }
    std::printf("%d video packets written to %s\n", packets, argv[2]);
    std::fclose(in);
    std::fclose(out);
}
