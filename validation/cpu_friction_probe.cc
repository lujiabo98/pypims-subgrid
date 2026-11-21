// Compile the production host formula; Decimal algebra is evaluated separately.
// 编译生产主机公式，Decimal 代数参照在另一程序中计算。
#include "sgs_numerics.h"
#include <iostream>
#include <iomanip>
int main(){
 int count;std::cin>>count;std::cout<<std::setprecision(17);
 for(int j=0;j<count;++j){double cf,dt,ux,uy,ax,ay;std::cin>>cf>>dt>>ux>>uy>>ax>>ay;
  if(!std::cin)return 2;
  auto v=GC::sgs::manning(GC::Vector2(ax,ay),cf,dt,GC::Vector2(ux,uy));
  std::cout<<v.x<<' '<<v.y<<'\n';
 }
 return 0;
}
