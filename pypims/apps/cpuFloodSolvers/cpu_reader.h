#pragma once
#include "field_reader.h"
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <cmath>
namespace sgcpu {
// Checked text parsing preserves file semantics, including a final newline.
// 校验文本解析保留输入文件语义，正确处理最后一行换行。
class Reader:public GC::fieldReader {
 static void check(bool ok,const std::string& file){if(!ok)throw std::runtime_error("Invalid field input: "+file);}
 static bool blank(const std::string& s){return s.find_first_not_of(" \t\r\n")==std::string::npos;}
 static size_t count(std::ifstream& f,const std::string& file,size_t upper){
  std::string line,extra;check(bool(std::getline(f,line)),file);check(bool(std::getline(f,line)),file);std::istringstream in(line);long long n=-1;check(bool(in>>n)&&n>=0&&size_t(n)<=upper&&!(in>>extra),file);check(bool(std::getline(f,line)),file);return size_t(n);
 }
 static GC::Vector3 vector(std::istringstream& in,int dimensions,const std::string& file){
  GC::Vector3 v(0,0,0);check(bool(in>>v.x),file);if(dimensions>1)check(bool(in>>v.y),file);if(dimensions>2)check(bool(in>>v.z),file);
  // Scalar files may carry the two zero components emitted by backup writers.
  // 标量文件可携带备份文件写出的两个零分量。
  std::vector<double> rest;double a;while(in>>a)rest.push_back(a);check(in.eof()&&rest.size()<=size_t(3-dimensions),file);for(double a:rest)check(a==0,file);
  check(std::isfinite(v.x)&&std::isfinite(v.y)&&std::isfinite(v.z),file);return v;
 }
 static bool series(const std::string& file,int dimensions,std::vector<double>& t,std::vector<GC::Vector3>& v){
  std::ifstream f(file);if(!f)return false;std::string line;
  while(std::getline(f,line)){if(blank(line))continue;std::istringstream in(line);double time;check(bool(in>>time)&&std::isfinite(time),file);t.push_back(time);v.push_back(vector(in,dimensions,file));}return true;
 }
public:
 std::vector<std::vector<double>> time_series,data_time_series;
 std::vector<std::vector<GC::Vector3>> boundary_source,data_source;
 std::map<GC::Flag,GC::Flag> region_mask;
 Reader(const std::string& root,const std::string& name,size_t n,int dimensions){
  std::string file=root+name+".dat",line;std::ifstream f(file);check(bool(f),file);size_t rows=count(f,file,n);check(rows==n,file);
  for(size_t j=0;j<rows;++j){check(bool(std::getline(f,line)),file);std::istringstream in(line);unsigned id;check(bool(in>>id)&&id<n&&!data.count(id),file);data[id]=vector(in,dimensions,file);}
  rows=count(f,file,n);for(size_t j=0;j<rows;++j){check(bool(std::getline(f,line)),file);std::istringstream in(line);unsigned id,a,b,c;std::string extra;check(bool(in>>id>>a>>b>>c)&&!(in>>extra)&&id<n&&!boundary_type.count(id)&&a<=4&&b<=3&&c<65536,file);boundary_type[id]=GC::ShortTripleFlag(a,b,c);}
  while(std::getline(f,line))check(blank(line),file);
  for(unsigned j=0;;++j){std::vector<double> t;std::vector<GC::Vector3> v;if(!series(root+name+"_BC_"+std::to_string(j)+".dat",dimensions,t,v))break;time_series.push_back(t);boundary_source.push_back(v);}
  file=root+name+"_mask.dat";std::ifstream mask(file);if(!mask)return;rows=count(mask,file,n);
  for(size_t j=0;j<rows;++j){check(bool(std::getline(mask,line)),file);std::istringstream in(line);unsigned id,value;std::string extra;check(bool(in>>id>>value)&&!(in>>extra)&&id<n&&!region_mask.count(id),file);region_mask[id]=value;}
  file=root+name+"_source_all.dat";std::ifstream all(file);
  if(all){check(bool(std::getline(all,line)),file);std::istringstream header(line);unsigned regions;check(bool(header>>regions)&&regions>0&&regions<=n,file);data_time_series.resize(regions);data_source.resize(regions);
   while(std::getline(all,line)){if(blank(line))continue;std::istringstream in(line);double t;check(bool(in>>t)&&std::isfinite(t),file);for(unsigned j=0;j<regions;++j){double value;check(bool(in>>value)&&std::isfinite(value),file);data_time_series[j].push_back(t);data_source[j].push_back(GC::Vector3(value,0,0));}std::string extra;check(!(in>>extra),file);}
  }else for(unsigned j=0;;++j){std::vector<double> t;std::vector<GC::Vector3> v;if(!series(root+name+"_source_"+std::to_string(j)+".dat",dimensions,t,v))break;data_time_series.push_back(t);data_source.push_back(v);}
 }
};
}
