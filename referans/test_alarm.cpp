#include "AlarmLogic.h"
#include <cassert>
#include <iostream>
using namespace mindmeet;
int main(){
 Input a{1000,8000,2000,5000,0,true,false,false,false,false,false,false,false,0};
 assert(evaluate(a).mode==Mode::Idle);
 a.now=1100; assert(evaluate(a).mode==Mode::Prep && evaluate(a).beeps==0);
 a.now=1700; Result r=evaluate(a); assert(r.beeps==1);
 a.consumed=r.consumed; assert(evaluate(a).beeps==0);
 a.now=1940; assert(evaluate(a).beeps==2);
 a.now=2000; assert(evaluate(a).beeps==3);
 a.quiet=true; r=evaluate(a); assert(r.beeps==0);
 a.quiet=false; a.consumed=r.consumed; assert(evaluate(a).beeps==0);
 a.consumed=0; a.now=2021; assert(evaluate(a).beeps==0);
 a.now=2000; a.snoozeUntil=2240; assert(evaluate(a).beeps==0);
 a.now=2240; r=evaluate(a); assert(r.beeps==1);
 a.consumed=r.consumed; assert(evaluate(a).beeps==0);
 a.consumed=0; a.snoozeUntil=0; a.now=2000;
 a.live=true; assert(evaluate(a).mode==Mode::Live && !evaluate(a).beeps);
 a.live=false; a.otherLive=true; assert(!evaluate(a).beeps); a.otherLive=false;
 a.clockOk=false; assert(evaluate(a).mode==Mode::ClockInvalid && !evaluate(a).beeps);
 a.clockOk=true; a.cancelled=true; assert(!evaluate(a).beeps);
 a.cancelled=false; a.muted=true; assert(!evaluate(a).beeps);
 a.muted=false; a.dismissed=true; assert(!evaluate(a).beeps);
 a.dismissed=false; a.validUntil=a.now; assert(!evaluate(a).beeps);
 a.validUntil=8000; a.now=5000; assert(evaluate(a).mode==Mode::Ended);
 std::cout<<"Alarm checks passed\n";
}
