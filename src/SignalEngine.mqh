//+------------------------------------------------------------------+
//| SignalEngine.mqh                                                 |
//| Pure closed-bar signal evaluation (no handles, no trading)       |
//+------------------------------------------------------------------+
#ifndef SMCTREND_SIGNALENGINE_MQH
#define SMCTREND_SIGNALENGINE_MQH

#include "Types.mqh"

//--- Inputs to the pure signal evaluation on one closed bar
struct SignalInputs
  {
   STResult st;              // SuperTrend latest closed-bar state
   bool     emaBullish;      // chart EMA trend up
   bool     emaBearish;      // chart EMA trend down
   bool     htfLongOK;       // HTF filter allows longs (true when disabled)
   bool     htfShortOK;      // HTF filter allows shorts (true when disabled)
   bool     smcLongOK;       // SMC filter allows longs (true when disabled)
   bool     smcShortOK;      // SMC filter allows shorts (true when disabled)
  };

//--- Output of the pure signal evaluation
struct SignalEvaluation
  {
   bool     rawLong;
   bool     rawShort;
   bool     longTrigger;
   bool     shortTrigger;
   string   longBlockReason;
   string   shortBlockReason;
   bool     firstObservation;
  };

class CSignalEngine
  {
public:
   //+--- Evaluate raw setup and entry triggers.
   //| hasPrevious=false on the first evaluated bar after attach: no trigger
   //| is produced, only raw states are reported so the caller can store them.
   static void Evaluate(const SignalInputs &in, ENUM_ENTRY_MODE mode,
                        bool hasPrevious, bool prevRawLong, bool prevRawShort,
                        SignalEvaluation &out)
     {
      out.firstObservation = !hasPrevious;
      out.rawLong  = (in.st.valid && in.st.dir == SMCTREND_DIR_BUY  && in.emaBullish && in.htfLongOK  && in.smcLongOK);
      out.rawShort = (in.st.valid && in.st.dir == SMCTREND_DIR_SELL && in.emaBearish && in.htfShortOK && in.smcShortOK);

      //--- Why is a long not aligned? Used only for diagnostics.
      if(!in.st.valid || in.st.dir != SMCTREND_DIR_BUY)
         out.longBlockReason = "SuperTrend not bullish";
      else if(!in.emaBullish)
         out.longBlockReason = "EMA trend not bullish";
      else if(!in.htfLongOK)
         out.longBlockReason = "HTF EMA filter blocked";
      else if(!in.smcLongOK)
         out.longBlockReason = "SMC filter blocked";
      else
         out.longBlockReason = "";

      //--- Why is a short not aligned? Used only for diagnostics.
      if(!in.st.valid || in.st.dir != SMCTREND_DIR_SELL)
         out.shortBlockReason = "SuperTrend not bearish";
      else if(!in.emaBearish)
         out.shortBlockReason = "EMA trend not bearish";
      else if(!in.htfShortOK)
         out.shortBlockReason = "HTF EMA filter blocked";
      else if(!in.smcShortOK)
         out.shortBlockReason = "SMC filter blocked";
      else
         out.shortBlockReason = "";

      out.longTrigger = false;
      out.shortTrigger = false;
      if(!hasPrevious)
         return; // never trade on the first observation after attach

      if(mode == ENTRY_FLIP_ONLY)
        {
         out.longTrigger  = in.st.valid && in.st.flipUp   && in.emaBullish && in.htfLongOK  && in.smcLongOK;
         out.shortTrigger = in.st.valid && in.st.flipDown && in.emaBearish && in.htfShortOK && in.smcShortOK;
        }
      else // ENTRY_SETUP_EDGE
        {
         out.longTrigger  = out.rawLong  && !prevRawLong;
         out.shortTrigger = out.rawShort && !prevRawShort;
        }
     }
  };

#endif // SMCTREND_SIGNALENGINE_MQH
