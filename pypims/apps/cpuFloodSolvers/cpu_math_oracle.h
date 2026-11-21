#pragma once
#include <cstddef>
#include <memory>
#include <string>

// Audit-only substitution of elementary functions, never a CPU prediction backend.
// 仅供审计的基本数学函数替换，不能作为 CPU 预测后端。
namespace sgcpu { namespace math_audit {
struct Request { int kind; double x,y; };
struct Device;
Device* device_create(int ordinal);
void device_evaluate(Device*,const Request*,double*,size_t);
void device_destroy(Device*) noexcept;
double sample(int kind,double x,double y,double fallback);
class Session {
 struct Impl;
 std::unique_ptr<Impl> impl_;
public:
 Session(const std::string& root,int threads);
 ~Session();
 bool enabled() const;
 void collect();
 void replay();
 void finish();
 void receipt(const std::string& root);
};
}}
