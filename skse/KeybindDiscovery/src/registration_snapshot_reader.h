#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <span>
#include <string_view>

namespace PassiveCapture::RegistrySnapshot
{
    // Exact SKSE 2.0.20 MSVC release layout, independently checked against
    // the compiled KEYR/CTLR serializers. No foreign STL methods are called.
    inline constexpr std::size_t maxTreeNodes = 4096;
    inline constexpr std::size_t maxTreeDepth = 64;
    inline constexpr std::size_t maxControlBytes = 256;

    struct RawMembership
    {
        std::uint64_t handle{};
        std::uint32_t rawKey{};
        std::array<char, maxControlBytes + 1> control{};
    };

    struct CopyResult
    {
        std::size_t count{};
        bool complete{};
        bool invalid{};
    };

    namespace detail {
        struct TreeHeader
        {
            std::uintptr_t head;
            std::uint64_t count;
        };

        struct TreeNode
        {
            std::uintptr_t left;
            std::uintptr_t parent;
            std::uintptr_t right;
            unsigned char color;
            unsigned char nil;
        };
        static_assert(sizeof(TreeHeader) == 0x10 && sizeof(TreeNode) == 0x20);

        enum class Walk { complete, bounded, invalid };

        template<class Reader, class T>
        bool ReadAt(const Reader& read, std::uintptr_t base, std::size_t offset, T& value)
        {
            return base && offset <= std::numeric_limits<std::uintptr_t>::max() - base &&
                read(base + offset, &value, sizeof(value));
        }

        template<class Reader, class Visit>
        Walk WalkTree(const Reader& read, std::uintptr_t object, std::size_t headerOffset, const Visit& visit)
        {
            TreeHeader header{};
            TreeNode head{};
            if (!ReadAt(read, object, headerOffset, header) || header.count > maxTreeNodes ||
                !ReadAt(read, header.head, 0, head) || head.nil != 1 || head.color > 1) {
                return Walk::invalid;
            }
            if (!header.count) {
                return head.left == header.head && head.parent == header.head && head.right == header.head ?
                    Walk::complete : Walk::invalid;
            }
            std::size_t visited{};
            std::uintptr_t first{}, last{};
            const auto traverse = [&](auto& self, std::uintptr_t address, std::uintptr_t parent,
                                      std::size_t depth) -> Walk {
                if (address == header.head) return Walk::complete;
                TreeNode node{};
                if (depth > maxTreeDepth || visited >= header.count ||
                    !ReadAt(read, address, 0, node) || node.nil || node.color > 1 || node.parent != parent ||
                    (node.left == node.right && node.left != header.head)) {
                    return Walk::invalid;
                }
                ++visited;
                auto status = self(self, node.left, address, depth + 1);
                if (status != Walk::complete) return status;
                if (!first) first = address;
                last = address;
                status = visit(address);
                return status == Walk::complete ? self(self, node.right, address, depth + 1) : status;
            };
            const auto status = traverse(traverse, head.parent, header.head, 1);
            if (status != Walk::complete) return status;
            return visited == header.count && first == head.left && last == head.right ?
                Walk::complete : Walk::invalid;
        }
    }

    // Caller must own the particular registry's native lock throughout the
    // traversal. All returned bytes are independent of SKSE object lifetimes.
    template<class Reader>
    CopyResult CopyMap(const Reader& read, std::uintptr_t holder, bool controls, std::span<RawMembership> output)
    {
        using namespace detail;
        std::size_t count{};
        std::optional<std::uintptr_t> previousKey;
        const auto status = WalkTree(read, holder, 0x08, [&](std::uintptr_t keyNode) {
            RawMembership entry{};
            std::uintptr_t key{};
            if (controls) {
                if (!ReadAt(read, keyNode, 0x20, key)) return Walk::invalid;
            } else {
                if (!ReadAt(read, keyNode, 0x20, entry.rawKey)) return Walk::invalid;
                key = entry.rawKey;
            }
            if (previousKey && key <= *previousKey) return Walk::invalid;
            previousKey = key;
            bool copiedKey = false;
            std::optional<std::uint64_t> previousHandle;
            return WalkTree(read, keyNode, 0x28, [&](std::uintptr_t setNode) {
                if (count == output.size()) return Walk::bounded;
                if (!copiedKey) {
                    if (controls && key) {
                        std::size_t i{};
                        for (; i < entry.control.size(); ++i) {
                            if (!ReadAt(read, key, i, entry.control[i])) return Walk::invalid;
                            if (!entry.control[i]) break;
                        }
                        if (i == entry.control.size()) return Walk::invalid;
                    }
                    copiedKey = true;
                }
                if (!ReadAt(read, setNode, 0x20, entry.handle) ||
                    (previousHandle && entry.handle <= *previousHandle)) return Walk::invalid;
                previousHandle = entry.handle;
                output[count++] = entry;
                return Walk::complete;
            });
        });
        // Reject structurally unverified maps as a whole. A bounded prefix
        // contains only rows copied before the limit and is marked partial.
        return status == Walk::invalid ? CopyResult{0, false, true} : CopyResult{count, status == Walk::complete, false};
    }
}
