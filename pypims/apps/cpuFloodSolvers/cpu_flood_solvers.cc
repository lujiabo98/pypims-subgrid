#include "cpu_flood_solvers.h"
#include "cpu_data.h"
#include "cpu_diagnostics.h"
#include "cpu_operators.h"
#include "cpu_parallel.h"
#if PYPIMS_ENABLE_AUDIT && PYPIMS_ENABLE_CUDA
#include "cpu_math_oracle.h"
#endif
#include <chrono>
#include <thread>
#include <cstdlib>
#ifdef _OPENMP
#include <omp.h>
#endif
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#else
#include <sched.h>
#endif

namespace {
using namespace sgcpu;
// OpenMP settings are restored even if loading or integration throws.
// 即使加载或求解异常，也恢复调用前的 OpenMP 设置。
class Threads {
 int old_=1,dynamic_=0;
public:
 int count=1,available=1;
 explicit Threads(int requested){
  available=std::max(1u,std::thread::hardware_concurrency());
#ifdef _WIN32
  DWORD_PTR process=0,system=0;if(GetProcessAffinityMask(GetCurrentProcess(),&process,&system)){int n=0;while(process){n+=int(process&1);process>>=1;}available=std::max(n,1);}
#else
  cpu_set_t set;if(sched_getaffinity(0,sizeof(set),&set)==0)available=CPU_COUNT(&set);
#endif
  for(const char* key:{"SLURM_CPUS_PER_TASK","LAB_THREADS","OMP_THREAD_LIMIT"})if(const char* value=std::getenv(key)){char* end=nullptr;long v=std::strtol(value,&end,10);require(v>0&&v<=std::numeric_limits<int>::max()&&end&&!*end,std::string("Invalid CPU allocation: ")+key);available=std::min(available,int(v));}
#ifdef _OPENMP
  old_=omp_get_max_threads();dynamic_=omp_get_dynamic();count=requested?requested:std::min(available,old_);
  require(count>0&&count<=available,"CPU thread count exceeds allocated affinity");omp_set_dynamic(0);omp_set_num_threads(count);
  // Verify the team actually created by the runtime, including runtime limits.
  // 核对运行时实际创建的线程组，包括运行时自身施加的限制。
  int actual=parallel_team_size();
  if(actual!=count&&requested){omp_set_num_threads(old_);omp_set_dynamic(dynamic_);throw std::runtime_error("OpenMP runtime cannot create the requested CPU team");}
  count=actual;
#else
  require(requested<=1,"OpenMP is disabled; only one CPU thread is available");
#endif
 }
 ~Threads(){
#ifdef _OPENMP
  omp_set_num_threads(old_);omp_set_dynamic(dynamic_);
#endif
 }
};
}

int run_cpu(const std::string& root,int num_threads){
 using namespace sgcpu;Threads threads(num_threads);const auto started=std::chrono::steady_clock::now();
 require(!exists(root+"/input/audit_update_buffers.dat"),"Production device-buffer capture requires the GPU audit backend");
#if PYPIMS_ENABLE_AUDIT && PYPIMS_ENABLE_CUDA
 math_audit::Session math_oracle(root,threads.count);
#else
 require(!exists(root+"/input/audit_cuda_math.dat"),"CUDA math substitution requires an audit CUDA build; it is not a CPU-only backend");
#endif
 auto elapsed=[](std::chrono::steady_clock::time_point t){return std::chrono::duration<double>(std::chrono::steady_clock::now()-t).count();};
 double output_seconds=0,diagnostic_seconds=0;
 require(exists(root+"/input/mesh/DEM.txt"),"Missing CPU DEM");
 require(!exists(root+"/input/partition.json"),"run_cpu requires a global num_of_sections=1 case");
 double current,end,interval,backup_interval,cfl=.5,max_dt=1e30;
 std::ifstream times(root+"/input/times_setup.dat");require(bool(times>>current>>end>>interval>>backup_interval),"Invalid times_setup.dat");
 require(is_finite(current)&&is_finite(end)&&is_finite(interval)&&is_finite(backup_interval)&&current>=0&&end>current&&interval>0&&backup_interval>0,"Invalid CPU simulation times");
 std::string extra;require(!(times>>extra),"Extra simulation time values");
 std::ifstream numerics(root+"/input/numerics.dat");if(numerics)require(bool(numerics>>cfl>>max_dt)&&is_finite(cfl)&&is_finite(max_dt)&&cfl>0&&cfl<=.5&&max_dt>0,"Invalid numerics.dat");
 validate_mesh(root+"/input/mesh/DEM.txt");
 auto mesh_ptr=std::make_shared<CartesianFvMesh>((root+"/input/mesh/DEM.txt").c_str());fvMeshQueries mesh(mesh_ptr);size_t n=mesh.Cell.size();require(n>0,"Empty CPU mesh");
 std::vector<double> area(mesh.Cell.Volume.begin(),mesh.Cell.Volume.end()),gravity(n,9.81),eta(n),dh(n),dt_values(n),qflux(4*n),factor(n,1.),width(4*n);
 std::vector<Vector> centres(mesh.Cell.Centroid.begin(),mesh.Cell.Centroid.end()),dq(n),balanced(4*n),riemann(4*n),bed(4*n);
 std::vector<ShortDualHandle> neighbours(4*n);for(size_t j=0;j<n;++j){const auto& nb=*(mesh.Cell.Neighbours.begin()+j);require(nb.size()==4,"CPU requires Cartesian cells");for(size_t k=0;k<4;++k)neighbours[k*n+j]=nb[k];}
 std::string fields=root+"/input/field/";
 Field<double> z(fields,"z",mesh),h(fields,"h",mesh),manning(fields,"manning",mesh),rain(fields,"precipitation",mesh),cumulative(fields,"cumulative_depth",mesh),conductivity(fields,"hydraulic_conductivity",mesh),capillary(fields,"capillary_head",mesh),theta(fields,"water_content_diff",mesh),sink(fields,"sewer_sink",mesh);
 Field<Vector> q(fields,"hU",mesh);for(auto& v:sink.data)v=-1.*v;
 for(double v:h.data)require(v>=0,"Negative initial CPU depth");
 Geometry geometry(root+"/input/mesh",n);View s=geometry.view;
 s.audit_face_flux=qflux.data();s.draining_factor=s.use_sgs?factor.data():nullptr;
 s.balanced_face_momentum=s.use_sgs?balanced.data():nullptr;
 s.riemann_face_momentum=s.use_sgs?riemann.data():nullptr;s.bed_face_momentum=s.use_sgs?bed.data():nullptr;s.face_wet_width=s.use_sgs?width.data():nullptr;
 bool one_step=false;
#if !PYPIMS_ENABLE_AUDIT
 for(const char* file:{"audit_state.bin","audit_one_step.enabled","audit_inflow_cumulative.dat"})require(!exists(root+"/input/"+file),std::string("Audit-only input requires PYPIMS_ENABLE_AUDIT=ON: ")+file);
#endif
 require(!exists(root+"/input/audit_inflow_cumulative.dat"),"CPU cumulative inflow replay is not enabled; use the frozen GPU audit tool");
#if PYPIMS_ENABLE_AUDIT
 std::ifstream state(root+"/input/audit_state.bin",std::ios::binary);if(state){std::vector<double>a(3*n);state.read(reinterpret_cast<char*>(a.data()),a.size()*8);require(bool(state)&&state.peek()==std::ifstream::traits_type::eof(),"Invalid audit state");for(size_t j=0;j<n;++j){require(is_finite(a[3*j])&&a[3*j]>=0&&is_finite(a[3*j+1])&&is_finite(a[3*j+2]),"Invalid audit values");h.data[j]=a[3*j];q.data[j]=Vector(a[3*j+1],a[3*j+2]);}}
 one_step=exists(root+"/input/audit_one_step.enabled");
#endif
 Clock clock;clock.add(h.times);clock.add(q.times);clock.add(rain.data_times);
 auto update_eta=[&](){
  parallel_cells(n,[&](unsigned j){eta[j]=s.use_sgs?sgs::eta(s,unsigned(j),h.data[j]*area[j],Lookup{}):h.data[j]+z.data[j];});
 };
 auto next_dt=[&](){
  parallel_cells(n,[&](unsigned j){if(!is_finite(h.data[j])||h.data[j]<0||!is_finite(q.data[j]))dt_values[j]=-1;else ops::cfl_cell(unsigned(j),gravity.data(),h.data.data(),q.data.data(),area.data(),dt_values.data(),cfl,unsigned(n),s,Lookup{});});
  double dt=60.;for(double v:dt_values){require(is_finite(v)&&v>0,"Invalid CPU CFL candidate");dt=std::min(dt,v);}return dt;
 };
 double next_output=0,backup=0;while(next_output<current)next_output+=interval;while(backup<current)backup+=backup_interval;
 std::vector<double> maximum=h.data;z.update(current,mesh);h.update(current,mesh);q.update(current,mesh);
 Output output(root,mesh);update_eta();auto stamp=std::chrono::steady_clock::now();output.state(current,h.data,eta,q.data);next_output+=interval;output_seconds+=elapsed(stamp);
 MassAudit mass(root,h.data,area,neighbours,q.codes,s);LocalAudit local(root,n,s);
 std::ofstream steps(root+"/output/timestep_log.txt");steps<<std::setprecision(17);require(bool(steps),"Cannot create CPU timestep log");
 double dt=one_step?next_dt():.005;size_t count=0;
 const double loading_seconds=elapsed(started)-output_seconds;
 std::cout<<"CPU backend: "<<threads.count<<" threads, "<<n<<" cells, SGS="<<s.use_sgs<<std::endl;
 do{
  dt=std::min(dt,end-current);dt=clock.limit(current,std::min(dt,max_dt));if(next_output>current+1e-10)dt=std::min(dt,next_output-current);
  require(is_finite(dt)&&dt>0,"Invalid/non-advancing CPU time step");s.step_dt=dt;
  stamp=std::chrono::steady_clock::now();mass.begin(h.data,cumulative.data);local.begin(h.data,q.data,area);diagnostic_seconds+=elapsed(stamp);
  update_eta();h.update(current+(one_step?0.:.5*dt),mesh);q.update(current+(one_step?0.:.5*dt),mesh);
#if PYPIMS_ENABLE_AUDIT && PYPIMS_ENABLE_CUDA
  if(math_oracle.enabled()){
   // Serial collection/replay permits checked exceptions outside OpenMP regions.
   // 串行采集和回放，保证校验异常不跨越 OpenMP 并行区。
   auto raw=[&](unsigned j){ops::cartesian_cell(j,gravity.data(),h.data.data(),h.boundary.data(),z.data.data(),z.boundary.data(),q.data.data(),q.boundary.data(),unsigned(n),neighbours.data(),unsigned(n),centres.data(),area.data(),dh.data(),dq.data(),s,h.codes.data(),q.codes.data(),Lookup{});};
   math_oracle.collect();for(unsigned j=0;j<n;++j)raw(j);
   math_oracle.replay();for(unsigned j=0;j<n;++j)raw(j);math_oracle.finish();
  }else
#endif
  parallel_cells(n,[&](unsigned j){ops::cartesian_cell(unsigned(j),gravity.data(),h.data.data(),h.boundary.data(),z.data.data(),z.boundary.data(),q.data.data(),q.boundary.data(),unsigned(n),neighbours.data(),unsigned(n),centres.data(),area.data(),dh.data(),dq.data(),s,h.codes.data(),q.codes.data(),Lookup{});});
  if(s.use_sgs){
  parallel_cells(n,[&](unsigned j){for(unsigned k=0;k<4;k+=3){auto nb=neighbours[k*n+j];if(nb.is_boundary())continue;unsigned source=4*nb.get_global_id()+(k==0?2:1),target=4*unsigned(j)+k;sgs::receive(s,target,qflux[source],riemann[source].x,riemann[source].y,width[source]);if(s.audit_local_faces)s.audit_local_faces[24*target+20]=s.audit_local_faces[24*source+20];}});
  parallel_cells(n,[&](unsigned j){ops::draining_cell(unsigned(j),h.data.data(),area.data(),unsigned(n),s);});
  parallel_cells(n,[&](unsigned j){ops::limited_cell(unsigned(j),area.data(),unsigned(n),neighbours.data(),unsigned(n),dh.data(),dq.data(),s);});
  }
#if PYPIMS_ENABLE_AUDIT && PYPIMS_ENABLE_CUDA
  if(math_oracle.enabled()){
   // Restore the original conserved momentum before replay, and negate once.
   // 回放前恢复原守恒动量，通量散度只取反一次。
   for(unsigned j=0;j<n;++j){dh[j]=-1.*dh[j];dq[j]=-1.*dq[j];}
   const auto original_q=q.data;
   auto friction=[&](unsigned j){ops::friction_cell(j,gravity.data(),manning.data.data(),h.data.data(),q.data.data(),dq.data(),dt,unsigned(n),area.data(),s,Lookup{});};
   math_oracle.collect();for(unsigned j=0;j<n;++j)friction(j);
   math_oracle.replay();std::copy(original_q.begin(),original_q.end(),q.data.begin());
   for(unsigned j=0;j<n;++j)friction(j);math_oracle.finish();
  }else
#endif
  parallel_cells(n,[&](unsigned j){{dh[j]=-1.*dh[j];dq[j]=-1.*dq[j];ops::friction_cell(unsigned(j),gravity.data(),manning.data.data(),h.data.data(),q.data.data(),dq.data(),dt,unsigned(n),area.data(),s,Lookup{});}});
  stamp=std::chrono::steady_clock::now();local.finish(current,dt);diagnostic_seconds+=elapsed(stamp);if(one_step)break;
  q.update(current+dt,mesh);
  // Match the frozen CUDA Euler kernel's single-rounded multiply-add.
  // 与冻结 CUDA Euler 内核保持一致，乘加仅舍入一次。
  parallel_cells(n,[&](unsigned j){h.data[j]=std::fma(dt,dh[j],h.data[j]);});
  stamp=std::chrono::steady_clock::now();mass.advection(h.data);diagnostic_seconds+=elapsed(stamp);
  rain.update_data(current+.5*dt);
  parallel_cells(n,[&](unsigned j){ops::source_cell(unsigned(j),h.data.data(),q.data.data(),conductivity.data.data(),capillary.data.data(),theta.data.data(),cumulative.data.data(),rain.data.data(),sink.data.data(),dt,unsigned(n));});
  h.update(current+dt,mesh);stamp=std::chrono::steady_clock::now();mass.finish(current,dt,h.data,rain.data,sink.data,cumulative.data);diagnostic_seconds+=elapsed(stamp);
  parallel_cells(n,[&](unsigned j){maximum[j]=fmax(maximum[j],h.data[j]);});
  current+=dt;double executed=dt;dt=next_dt();stamp=std::chrono::steady_clock::now();
  if(count%100==0){update_eta();output.gauges(current,h.data,eta,q.data);}if(count%10000==0)std::cout<<current<<std::endl;
  steps<<current<<' '<<executed<<'\n';++count;
  if(current>=next_output-1e-10){update_eta();output.state(current,h.data,eta,q.data);next_output+=interval;}
  if(current>=backup-1e-10){output.backup(h,"h_backup",current,mesh);output.backup(q,"hU_backup",current,mesh);while(backup<=current+1e-10)backup+=backup_interval;}
  output_seconds+=elapsed(stamp);
 }while(current<end);
 stamp=std::chrono::steady_clock::now();output.maximum(current,maximum);output_seconds+=elapsed(stamp);double total=elapsed(started);
 std::ofstream perf(root+"/output/performance.json");perf<<std::setprecision(17)<<"{\"backend\":\"cpu\",\"threads\":"<<threads.count<<",\"available_cpus\":"<<threads.available<<",\"total_seconds\":"<<total<<",\"loading_seconds\":"<<loading_seconds<<",\"compute_seconds\":"<<total-loading_seconds-output_seconds-diagnostic_seconds<<",\"communication_seconds\":0,\"output_seconds\":"<<output_seconds<<",\"diagnostic_seconds\":"<<diagnostic_seconds<<"}\n";
 std::ofstream runtime(root+"/output/runtime.txt");runtime<<std::setprecision(17)<<"Total wall runtime: "<<total<<" s\n";
#if PYPIMS_ENABLE_AUDIT && PYPIMS_ENABLE_CUDA
 math_oracle.receipt(root);
#endif
 std::cout<<"CPU successfully finished at "<<current<<std::endl;return 0;
}
