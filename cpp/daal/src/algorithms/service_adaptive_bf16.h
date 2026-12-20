/*******************************************************************************
* Copyright contributors to the oneDAL project
*
* Licensed under the Apache License, Version 2.0 (the "License");
* you may not use this file except in compliance with the License.
* You may obtain a copy of the License at
*
*     http://www.apache.org/licenses/LICENSE-2.0
*
* Unless required by applicable law or agreed to in writing, software
* distributed under the License is distributed on an "AS IS" BASIS,
* WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
* See the License for the specific language governing permissions and
* limitations under the License.
*******************************************************************************/

#ifndef __SERVICE_ADAPTIVE_BF16_H__
#define __SERVICE_ADAPTIVE_BF16_H__

#include "services/daal_defines.h"
namespace daal::internal
{
class AdaptiveBF16Cache;
}
#if !defined(DAAL_REF) && defined(TARGET_X86_64)
    #include <cmath>
    #include <cstdlib>
    #include <cstring>
    #include <limits>
    #include <type_traits>
    #include "src/data_management/service_numeric_table.h"
    #include "src/externals/service_blas.h"
    #include "src/threading/threading.h"

namespace daal
{
namespace internal
{
inline MKL_BF16 roundToBF16(float value)
{
    uint32_t bits;
    std::memcpy(&bits, &value, sizeof(bits));
    return static_cast<MKL_BF16>((bits + 0x7FFFU + ((bits >> 16) & 1U)) >> 16);
}

inline size_t adaptiveBF16Bytes(const char * mb)
{
    constexpr size_t unit = 1024 * 1024;
    if (!mb) return 256 * unit;
    size_t value = 0;
    for (; *mb; ++mb)
    {
        if (*mb < '0' || *mb > '9') return 0;
        const size_t digit = *mb - '0';
        if (value > (SIZE_MAX / unit - digit) / 10) return 0;
        value = value * 10 + digit;
    }
    return value * unit;
}

// Bound the prepared operands of one operation, including the optional training copy.
class AdaptiveBF16Budget
{
public:
    static constexpr size_t chunk = 32768;
    explicit AdaptiveBF16Budget(size_t bytes = adaptiveBF16Bytes(std::getenv("ONEDAL_ADAPTIVE_BF16_MAX_MB"))) : remaining(bytes) {}

    bool take(size_t rows, size_t features, bool snapshot = false)
    {
        const size_t bytes = 2 * sizeof(MKL_BF16) + (snapshot ? sizeof(float) : 0);
        if (!rows || !features || rows > remaining / bytes / features) return false;
        const size_t count  = rows * features;
        const size_t blocks = 1 + (count - 1) / chunk;
        if (blocks > (remaining - count * bytes) / sizeof(unsigned)) return false;
        remaining -= count * bytes + blocks * sizeof(unsigned);
        return true;
    }

private:
    size_t remaining;
};

inline bool useAdaptiveKnn(size_t queries, bool cached, bool split = false)
{
    // The first inference also has to convert and copy the training set.
    return queries >= (cached ? 256u : 1024u) * (split ? 2u : 1u);
}

template <CpuType cpu>
class AdaptiveBF16Operand
{
public:
    bool hasResidual() const { return _split; }

    // A prefix can reject a one-component representation. Acceptance still scans every element.
    static bool needsSplit(const float * src, size_t count)
    {
        const unsigned flags = classify(src, services::internal::min<cpu, size_t>(count, 128));
        return (flags & needsResidual) && (flags & offGrid);
    }

    static bool needsSplit(const NumericTable & table)
    {
        ReadRows<float, cpu> row(const_cast<NumericTable &>(table), 0, 1);
        return !row.status().ok() || !row.get() || needsSplit(row.get(), table.getNumberOfColumns());
    }

    bool prepare(const NumericTable & table, bool allowResidual = true)
    {
        const size_t rows = table.getNumberOfRows();
        const size_t cols = table.getNumberOfColumns();
        if (!cols || rows > SIZE_MAX / sizeof(float) / cols) return false;
        ReadRows<float, cpu> block(const_cast<NumericTable &>(table), 0, rows);
        return block.status().ok() && prepare(block.get(), rows * cols, allowResidual);
    }

    bool prepare(const float * src, size_t count, bool allowResidual = true)
    {
        if (!src || !count || count > SIZE_MAX / sizeof(float)) return false;
        if (_hi.size() != count && !_hi.reset(count)) return false;
        constexpr size_t chunk = AdaptiveBF16Budget::chunk;
        const size_t blocks    = 1 + (count - 1) / chunk;
        if (_flags.size() != blocks && !_flags.reset(blocks)) return false;

        threader_for_optional(blocks, 1, [&](size_t block) {
            const size_t begin = block * chunk;
            const size_t end   = services::internal::min<cpu, size_t>(begin + chunk, count);
            _flags[block]      = classify(src + begin, end - begin);
        });
        unsigned flags = 0;
        for (size_t i = 0; i < blocks; i++) flags |= _flags[i];
        if (flags & invalid) return false;
        _scale = (flags & needsResidual) && !(flags & offGrid) ? byteScale : 1.f;
        _split = (flags & needsResidual) && (flags & offGrid);
        if (_split && !allowResidual) return false;
        if (_split && _lo.size() != count && !_lo.reset(count)) return false;
        threader_for_optional(blocks, 1, [&](size_t block) {
            const size_t begin = block * chunk;
            const size_t end   = services::internal::min<cpu, size_t>(begin + chunk, count);
            for (size_t i = begin; i < end; i++) _hi[i] = roundToBF16(src[i] * _scale);
            if (_split)
            {
                for (size_t i = begin; i < end; i++)
                {
                    const uint32_t bits = uint32_t(_hi[i]) << 16;
                    float high;
                    std::memcpy(&high, &bits, sizeof(high));
                    _lo[i] = roundToBF16(src[i] - high);
                }
            }
        });
        return true;
    }

    // Row-major C = alpha * A * B^T + beta * C. Accumulate corrections first.
    void multiply(const AdaptiveBF16Operand & b, size_t rowA, size_t rowB, MKL_INT m, MKL_INT n, MKL_INT k, float alpha, float beta,
                  float * out) const
    {
        alpha /= _scale * b._scale;
        const int previous = mkl_set_num_threads_local(1);
        auto add           = [&](const MKL_BF16 * x, const MKL_BF16 * y) {
            cblas_gemm_bf16bf16f32(CblasRowMajor, CblasNoTrans, CblasTrans, m, n, k, alpha, x + rowA * k, k, y + rowB * k, k, beta, out, n);
            beta = 1.f;
        };
        // The product of the two residuals is second order and intentionally omitted.
        daal::threader_isolate([&]() {
            if (_split) add(_lo.get(), b._hi.get());
            if (b._split) add(_hi.get(), b._lo.get());
            add(_hi.get(), b._hi.get());
        });
        mkl_set_num_threads_local(previous);
    }

private:
    static constexpr float byteScale = 255.f;
    enum : unsigned
    {
        invalid       = 1,
        needsResidual = 2,
        offGrid       = 4
    };
    static unsigned classify(const float * src, size_t count)
    {
        unsigned flags = 0;
        for (size_t i = 0; i < count; i++)
        {
            uint32_t bits;
            std::memcpy(&bits, src + i, sizeof(bits));
            const uint32_t magnitude = bits & 0x7fffffffU;
            // Avoid non-finite values, subnormals and overflow when rounding to BF16.
            flags |= ((magnitude && magnitude < 0x00800000U) || magnitude >= 0x7f7f8000U) ? invalid : 0;
            flags |= (bits & 0xffffU) ? needsResidual : 0;
            // A normalized byte can be recovered without a second component.
            const float scaled = magnitude <= 0x3f800000U ? src[i] * byteScale : -1.f;
            // Division by 255 may be compiled as multiplication by a rounded reciprocal.
            const float error = std::abs(scaled - std::floor(scaled + 0.5f));
            flags |= (scaled < 0 || error > scaled * std::numeric_limits<float>::epsilon()) ? offGrid : 0;
        }
        return flags;
    }

    TArray<unsigned, cpu> _flags;
    TArray<MKL_BF16, cpu> _hi, _lo;
    float _scale = 1.f;
    bool _split  = false;
};

// A wrapped training table may change between inferences without changing its address.
class AdaptiveBF16Cache
{
public:
    DAAL_NEW_DELETE();
    bool matches(const float * values, size_t count) const
    {
        return _original.size() == count && std::memcmp(values, _original.get(), count * sizeof(float)) == 0;
    }

    bool prepare(const float * values, size_t count, bool allowResidual)
    {
        if (!operand.prepare(values, count, allowResidual) || !_original.reset(count)) return false;
        std::memcpy(_original.get(), values, count * sizeof(float));
        return true;
    }

    const float * original() const { return _original.get(); }

    AdaptiveBF16Operand<avx512> operand;

private:
    TArray<float, avx512> _original;
};

inline bool useAdaptiveBF16(size_t rows, size_t columns, size_t features)
{
    constexpr size_t minRows     = 128;
    constexpr size_t minFeatures = 64;
    return daal_get_float32_matmul_precision() == Float32MatmulPrecision::adaptive_bf16 && rows >= minRows && columns >= minRows
           && features >= minFeatures && columns <= size_t((std::numeric_limits<MKL_INT>::max)())
           && features <= size_t((std::numeric_limits<MKL_INT>::max)()) && daal_has_amx_bf16();
}
} // namespace internal
} // namespace daal
#endif
#endif
