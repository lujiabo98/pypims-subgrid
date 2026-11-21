#ifndef PYPIMS_PRECISE_OUTPUT_H
#define PYPIMS_PRECISE_OUTPUT_H
#include <fstream>
#include <iomanip>
#include <vector>
#include <cstdint>

// Optional, lossless output in packed cell order. It never changes the state.
// 可选无损输出按紧凑格编号存储，不修改求解状态。
class PreciseOutput {
  using Scalar=GC::Scalar;
  using Field=GC::cuFvMappedField<Scalar,GC::on_cell>;
  Field &h_,&eta_,&maximum_;
  GC::cuFvMappedField<GC::Vector,GC::on_cell>& hu_;
  bool enabled_;size_t sequence_=0;std::string folder_;std::ofstream index_;
public:
  PreciseOutput(const std::string& root,Field& h,Field& eta,
                GC::cuFvMappedField<GC::Vector,GC::on_cell>& hu,Field& maximum,bool required):
    h_(h),eta_(eta),maximum_(maximum),hu_(hu),
    enabled_(required||std::ifstream(root+"/input/precise_output.enabled").good()),folder_(root+"/output/"){
    static_assert(sizeof(Scalar)==8,"Lossless output requires binary64");
    if(enabled_){index_.open(folder_+"state_index.csv");index_<<std::setprecision(17)<<"sequence,time_s,cells,columns,file\n";}
  }
  void write(double time){
    if(!enabled_)return;
    h_.data.sync();eta_.data.sync();hu_.data.sync();
    std::vector<double> values(4*h_.data.size());
    for(size_t j=0;j<h_.data.size();++j){
      values[4*j]=h_.data.host_ptr()[j];values[4*j+1]=eta_.data.host_ptr()[j];
      values[4*j+2]=hu_.data.host_ptr()[j].x;values[4*j+3]=hu_.data.host_ptr()[j].y;
    }
    std::string name="state_"+std::to_string(sequence_)+".bin";
    std::ofstream file(folder_+name,std::ios::binary);file.write(reinterpret_cast<char*>(values.data()),values.size()*8);
    if(!file)throw std::runtime_error("Unable to write exact state output");
    index_<<sequence_++<<','<<time<<','<<h_.data.size()<<",4,"<<name<<'\n';index_.flush();
  }
  void write_maximum(double time){
    if(!enabled_)return;
    maximum_.data.sync();
    std::ofstream f(folder_+"maximum_depth.bin",std::ios::binary);
    f.write(reinterpret_cast<char*>(maximum_.data.host_ptr()),maximum_.data.size()*sizeof(Scalar));
    if(!f)throw std::runtime_error("Unable to write exact maximum depth");
    std::ofstream meta(folder_+"precise_output.json");
    meta<<std::setprecision(17)<<"{\"schema\":\"pypims-state-v1\",\"dtype\":\"<f8\",\"columns\":[\"h\",\"eta\",\"hUx\",\"hUy\"],\"cells\":"<<h_.data.size()<<",\"end_time_s\":"<<time<<"}\n";
  }
};
#endif
