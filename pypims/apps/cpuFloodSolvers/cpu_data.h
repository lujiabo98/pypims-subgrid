#pragma once
#include "sgs_numerics.h"
#include "cpu_texture.h"
#include "mesh_fv_cartesian.h"
#include "mesh_fv_queries.h"
#include "field_reader.h"
#include "cpu_reader.h"
#include <type_traits>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <map>
#include <vector>
#include <stdexcept>
#include <algorithm>
#include <limits>
#include <cstdint>

namespace sgcpu {
using namespace GC;
inline bool exists(const std::string& p){return std::ifstream(p,std::ios::binary).good();}
inline void require(bool ok,const std::string& message){if(!ok)throw std::runtime_error(message);}
inline bool is_finite(Scalar v){return std::isfinite(v);}
inline bool is_finite(Vector v){return std::isfinite(v.x)&&std::isfinite(v.y);}
inline bool is_finite(Vector3 v){return std::isfinite(v.x)&&std::isfinite(v.y)&&std::isfinite(v.z);}

// Validate before entering the legacy mesh constructor, which assumes valid text.
// 先校验文本，再进入假定输入有效的历史网格构造器。
inline void validate_mesh(const std::string& path){
 std::ifstream input(path);std::string line,key,extra;long long sizes[2];double header[4];
 for(int i=0;i<6;++i){require(bool(std::getline(input,line)),"Truncated DEM header");std::istringstream row(line);
  if(i<2)require(bool(row>>key>>sizes[i])&&sizes[i]>0&&sizes[i]<=std::numeric_limits<int>::max(),"Invalid DEM dimensions");
  else require(bool(row>>key>>header[i-2])&&is_finite(header[i-2]),"Invalid DEM header value");
  require(!(row>>extra),"Extra DEM header values");
 }
 require(sizes[0]<=std::numeric_limits<int>::max()/sizes[1]&&header[2]>0,"DEM index range or cell size invalid");
 size_t valid=0;
 for(long long r=0;r<sizes[1];++r){require(bool(std::getline(input,line)),"Truncated DEM rows");std::istringstream row(line);
  for(long long c=0;c<sizes[0];++c){double z;require(bool(row>>z)&&is_finite(z),"Invalid DEM elevation");valid+=z>header[3];}
  require(!(row>>extra),"Extra DEM row values");
 }
 while(std::getline(input,line))require(line.find_first_not_of(" \t\r\n")==std::string::npos,"Extra DEM rows");
 require(valid>0,"Empty DEM domain");
}

// Table storage preserves every original binary32 value and cell/level index.
// 表存储保留原始 binary32 数值和格/层索引。
struct Table {std::vector<float> values;int levels=0,rows=0;};
using View=SGSView<const Table*>;
struct Lookup {
 float operator()(const Table* t,float x,float y)const {
  double p=double(x)-.5;int i=int(std::floor(p));unsigned w=unsigned(std::floor((p-i)*256.+.5));
  int row=std::max(0,std::min(t->rows-1,int(std::floor(y))));
  int lo=std::max(0,std::min(t->levels-1,i)),hi=std::max(0,std::min(t->levels-1,i+1));
  float a=t->values[size_t(row)*t->levels+lo],b=t->values[size_t(row)*t->levels+hi];
  return texture_blend(a,b,w);
 }
};
class Geometry {
 std::map<std::string,Table> tables_;
 Table& read(const std::string& root,const std::string& key,size_t expected=0){
  auto& t=tables_[key];std::string path=root+"/SGS_"+key+".dat";
  std::ifstream f(path,std::ios::binary|std::ios::ate);require(bool(f),"Missing SGS table: "+path);
  auto bytes=f.tellg();require(bytes>0 && bytes%4==0,"Invalid SGS byte count: "+path);
  size_t n=size_t(bytes)/4;require(!expected||n==expected,"SGS table size mismatch: "+path);
  t.values.resize(n);f.seekg(0);f.read(reinterpret_cast<char*>(t.values.data()),bytes);
  require(bool(f),"Truncated SGS table: "+path);
  for(float v:t.values)require(std::isfinite(v),"Non-finite SGS value: "+path);
  return t;
 }
public:
 View view{};
 Geometry(const std::string& root,size_t cells){
  if(!exists(root+"/SGS_Cell_Vol.dat")){
   require(!exists(root+"/sgs_ratio.txt"),"SGS marker without volume table");return;
  }
  auto& vol=read(root,"Cell_Vol");require(cells>0&&vol.values.size()%cells==0,"Invalid SGS cell count");
  view.use_sgs=true;view.num_levels=int(vol.values.size()/cells);require(view.num_levels>=2,"SGS needs at least two levels");
  std::ifstream ratio(root+"/sgs_ratio.txt");require(bool(ratio>>view.sgs_ratio)&&view.sgs_ratio>1,"Invalid SGS ratio");
  auto curve=[&](const std::string& name){auto& t=read(root,name,cells*view.num_levels);t.rows=int(cells);t.levels=view.num_levels;return &t;};
  auto scalar=[&](const std::string& name){return read(root,name,cells).values.data();};
  vol.rows=int(cells);vol.levels=view.num_levels;view.tex_vol=&vol;
  view.tex_z=curve("Cell_Z");view.tex_z_from_vol=curve("Cell_Z_from_Vol");
  view.tex_cell_aw=curve("Cell_Aw");view.tex_cell_pw=curve("Cell_Pw");
  view.d_cell_min_z=scalar("Cell_MinZ");view.d_cell_max_z=scalar("Cell_MaxZ");view.d_cell_max_vol=scalar("Cell_MaxVol");
  view.d_cell_max_aw=scalar("Cell_MaxAw");view.d_cell_max_pw=scalar("Cell_MaxPw");
  // Field assignment is explicit: no packed/contiguous halo assumptions.
  // 显式赋值，不依赖晕区或面编号的连续性假设。
#define SGS_FACE(letter,key) \
  view.tex_face_##letter##_area=curve("Face" key "_Area"); \
  view.tex_face_##letter##_width=curve("Face" key "_Width"); \
  view.d_face_##letter##_min_z=scalar("Face" key "_MinZ"); \
  view.d_face_##letter##_max_z=scalar("Face" key "_MaxZ"); \
  view.d_face_##letter##_max_area=scalar("Face" key "_MaxArea"); \
  view.d_face_##letter##_max_width=scalar("Face" key "_MaxWidth");
  SGS_FACE(e,"E") SGS_FACE(n,"N") SGS_FACE(w,"W") SGS_FACE(s,"S")
#undef SGS_FACE
  for(size_t j=0;j<cells;++j)require(view.d_cell_max_aw[j]>0&&view.d_cell_max_z[j]>=view.d_cell_min_z[j]&&view.d_cell_max_vol[j]>=0,"Invalid SGS cell geometry");
 }
};

// The CPU reader uses the same field files but checks IDs before indexing.
// CPU 使用相同字段文件，在索引数组前检查编号。
template<class T> struct Field {
 std::vector<T> data,boundary;
 std::vector<ShortTripleFlag> codes;
 std::vector<std::vector<Scalar>> times,data_times;
 std::vector<std::vector<Vector3>> sources,data_sources;
 std::map<Flag,Flag> mask;
 Field(const std::string& root,const std::string& name,fvMeshQueries& mesh){
  require(exists(root+name+".dat"),"Missing field: "+root+name+".dat");
  size_t n=mesh.Cell.size(),nb=mesh.Boundary.size();Reader f(root,name,n,std::is_same<T,Scalar>::value?1:2);
  require(f.data.size()==n,"Incomplete field: "+name);data.resize(n);boundary.resize(nb);codes.resize(nb);
  for(const auto& v:f.data){require(v.first<n&&is_finite(v.second),"Invalid field value/ID: "+name);data[v.first]=T(v.second);}
  std::vector<bool> assigned(nb,false);
  for(const auto& v:f.boundary_type){require(v.first<n,"Invalid boundary cell");
   for(auto b:*(mesh.Cell.Neighbours.begin()+v.first))if(b.is_boundary()){
    require(b.get_global_id()<nb,"Invalid boundary ID");codes[b.get_global_id()]=v.second;assigned[b.get_global_id()]=true;}}
  for(bool a:assigned)require(a,"Incomplete boundary types: "+name);
  times=f.time_series;sources=f.boundary_source;data_times=f.data_time_series;data_sources=f.data_source;mask=f.region_mask;
  validate(times,sources);validate(data_times,data_sources);
  for(auto c:codes)if(c.getx()==3)require(c.getz()<times.size(),"Invalid boundary source ID");
  for(auto m:mask)require(m.first<n&&m.second<data_times.size(),"Invalid source mask");
 }
 static void validate(const std::vector<std::vector<Scalar>>& t,const std::vector<std::vector<Vector3>>& v){
  require(t.size()==v.size(),"Source count mismatch");
  for(size_t i=0;i<t.size();++i){require(t[i].size()>=2&&t[i].size()==v[i].size(),"Invalid forcing series");
   for(size_t j=0;j<t[i].size();++j)require(is_finite(t[i][j])&&is_finite(v[i][j])&&(!j||t[i][j]>t[i][j-1]),"Non-increasing/non-finite forcing");}
 }
 static T value(const std::vector<Scalar>& t,const std::vector<Vector3>& v,Scalar now){
  auto it=std::lower_bound(t.begin()+1,t.end(),now);size_t j=it==t.end()?t.size()-1:size_t(it-t.begin());
  T a=T(v[j-1]),b=T(v[j]);return now<=t[j]?a+(b-a)*(now-t[j-1])/(t[j]-t[j-1]):b;
 }
 void update(Scalar now,fvMeshQueries& mesh){
  for(size_t j=0;j<codes.size();++j){auto op=*(mesh.Boundary.Opposite.begin()+j);auto c=codes[j];T a=data[op.get_global_id()];
   if(c.getx()==2){
    if(c.gety()<2)boundary[j]=a;
    else if(c.gety()==2)boundary[j]=-1.*a;
    else if(c.gety()==3){
     auto face=(*(mesh.Cell.HalfFacets.begin()+op.get_global_id()))[op.get_local_id()];
     Vector3 normal=uni(*(mesh.HalfFacet.Normal.begin()+face)),v=a;
     Vector3 sx=uni(perpend(normal)),sy=uni(cross(normal,sx));
     boundary[j]=T((-1.*dot(v,normal))*normal+dot(v,sx)*sx+dot(v,sy)*sy);
    }
   }else if(c.getx()==3)boundary[j]=value(times[c.getz()],sources[c.getz()],now);
   else if(c.getx()==4)throw std::runtime_error("CPU requires an unpartitioned global case");
  }
 }
 void update_data(Scalar now){
  std::vector<T> values(data_times.size());for(size_t j=0;j<values.size();++j)values[j]=value(data_times[j],data_sources[j],now);
  for(auto m:mask)data[m.first]=values[m.second];
 }
};

// Thread-independent clock: all boundary and source knots share one ordered list.
// 与线程数无关的时钟，边界和源项断点使用同一个有序列表。
struct Clock {
 std::vector<double> knots;
 void add(const std::vector<std::vector<double>>& t){for(auto& a:t)knots.insert(knots.end(),a.begin(),a.end());std::sort(knots.begin(),knots.end());}
 double limit(double t,double dt){auto i=std::upper_bound(knots.begin(),knots.end(),t+1e-9);return i==knots.end()?dt:std::min(dt,*i-t);}
};

class Output {
 int rows_=0,cols_=0;double x_=0,y_=0,dx_=0,nodata_=0;size_t sequence_=0;
 std::vector<size_t> ids_,gauges_;std::string root_;bool precise_;
 std::ofstream index_,hg_,eg_,qg_;
public:
 Output(const std::string& root,fvMeshQueries& mesh):root_(root+"/output/"),precise_(exists(root+"/input/precise_output.enabled")){
  std::ifstream dem(root+"/input/mesh/DEM.txt");std::string key;
  require(bool(dem>>key>>cols_>>key>>rows_>>key>>x_>>key>>y_>>key>>dx_>>key>>nodata_),"Invalid DEM header");
  require(rows_>0&&cols_>0&&dx_>0,"Invalid DEM dimensions");std::vector<double> v(size_t(rows_)*cols_);
  for(double& z:v)require(bool(dem>>z)&&is_finite(z),"Invalid DEM sample");
  for(int r=rows_-1;r>=0;--r)for(int c=0;c<cols_;++c)if(v[size_t(r)*cols_+c]>nodata_)ids_.push_back(size_t(r)*cols_+c);
  require(ids_.size()==mesh.Cell.size(),"DEM ownership mismatch");
  std::ifstream g(root+"/input/field/gauges_pos.dat");std::string line;
  while(std::getline(g,line)){if(line.find_first_not_of(" \t\r\n")==std::string::npos)continue;std::istringstream in(line);Vector p;require(bool(in>>p.x>>p.y),"Invalid gauge");
   double best=1e35;size_t id=0;for(size_t j=0;j<ids_.size();++j){Vector c=*(mesh.Cell.Centroid.begin()+j);c.x+=dx_*.5;c.y+=dx_*.5;double d=norm(p-c);if(d<best){best=d;id=j;}}gauges_.push_back(id);}
  std::ifstream explicit_ids(root+"/input/field/gauges_cell_ids.dat");if(explicit_ids){for(size_t& j:gauges_){require(bool(explicit_ids>>j)&&j<ids_.size(),"Invalid explicit gauge");}std::string extra;require(!(explicit_ids>>extra),"Extra gauge IDs");}
  hg_.open(root_+"h_gauges.dat");eg_.open(root_+"eta_gauges.dat");qg_.open(root_+"hU_gauges.dat");
  require(bool(hg_)&&bool(eg_)&&bool(qg_),"Cannot open CPU output files");hg_<<std::setprecision(17);eg_<<std::setprecision(17);qg_<<std::setprecision(17);
  if(precise_){index_.open(root_+"state_index.csv");index_<<std::setprecision(17)<<"sequence,time_s,cells,columns,file\n";}
 }
 void raster(const std::vector<double>& a,const std::string& name,double t){
  std::ostringstream tag;tag<<t;std::ofstream f(root_+name+"_"+tag.str()+".asc");require(bool(f),"Cannot write CPU raster");
  f<<std::setprecision(17)<<"ncols "<<cols_<<"\nnrows "<<rows_<<"\nxllcorner "<<x_<<"\nyllcorner "<<y_<<"\ncellsize "<<dx_<<"\nNODATA_value "<<nodata_<<'\n';
  std::vector<double> grid(size_t(rows_)*cols_,nodata_);for(size_t j=0;j<a.size();++j)grid[ids_[j]]=a[j];
  f<<std::scientific<<std::setprecision(12);for(int r=0;r<rows_;++r){for(int c=0;c<cols_;++c)f<<grid[size_t(r)*cols_+c]<<' ';f<<'\n';}
  require(bool(f),"Failed writing CPU raster");
 }
 void gauges(double t,const std::vector<double>& h,const std::vector<double>& e,const std::vector<Vector>& q){
  if(gauges_.empty())return;hg_<<t;eg_<<t;qg_<<t;for(size_t j:gauges_){hg_<<' '<<h[j];eg_<<' '<<e[j];qg_<<' '<<q[j];}hg_<<'\n';eg_<<'\n';qg_<<'\n';
 }
 void state(double t,const std::vector<double>& h,const std::vector<double>& e,const std::vector<Vector>& q){
  raster(h,"h",t);raster(e,"eta",t);std::vector<double>x(h.size()),y(h.size());
  for(size_t j=0;j<h.size();++j){x[j]=q[j].x;y[j]=q[j].y;}raster(x,"hUx",t);raster(y,"hUy",t);
  if(!precise_)return;std::vector<double> a(4*h.size());for(size_t j=0;j<h.size();++j){a[4*j]=h[j];a[4*j+1]=e[j];a[4*j+2]=q[j].x;a[4*j+3]=q[j].y;}
  std::string name="state_"+std::to_string(sequence_)+".bin";std::ofstream f(root_+name,std::ios::binary);f.write(reinterpret_cast<char*>(a.data()),a.size()*8);require(bool(f),"Failed exact CPU output");
  index_<<sequence_++<<','<<t<<','<<h.size()<<",4,"<<name<<'\n';index_.flush();
 }
 void maximum(double t,const std::vector<double>& h){raster(h,"h_max",t);if(!precise_)return;
  std::ofstream f(root_+"maximum_depth.bin",std::ios::binary);f.write(reinterpret_cast<const char*>(h.data()),h.size()*8);require(bool(f),"Failed exact CPU maximum");
  std::ofstream m(root_+"precise_output.json");m<<std::setprecision(17)<<"{\"schema\":\"pypims-state-v1\",\"dtype\":\"<f8\",\"columns\":[\"h\",\"eta\",\"hUx\",\"hUy\"],\"cells\":"<<h.size()<<",\"end_time_s\":"<<t<<"}\n";
 }
 template<class T>void backup(const Field<T>& f,const std::string& name,double t,fvMeshQueries& mesh){
  std::ostringstream tag;tag<<t;std::ofstream out(root_+name+"_"+tag.str()+".dat");require(bool(out),"Cannot write backup");
  out<<"$Element Number\n"<<f.data.size()<<"\n$Element_id  Value\n"<<std::scientific<<std::setprecision(20);
  for(size_t j=0;j<f.data.size();++j)out<<j<<"  "<<f.data[j]<<'\n';std::map<Flag,ShortTripleFlag> bc;
  for(size_t j=0;j<f.codes.size();++j)bc[(*(mesh.Boundary.Opposite.begin()+j)).get_global_id()]=f.codes[j];
  out<<"$Boundary Numbers\n"<<bc.size()<<"\n$Element_id Boundary_type\n";for(auto a:bc)out<<a.first<<"  "<<a.second<<'\n';require(bool(out),"Failed CPU backup");
 }
};
}
