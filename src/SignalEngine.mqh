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
   ENUM_ABLATION_MODE ablation; // P2.5 research arm (ABLATION_BASELINE = v1.11)
   bool     emaValid;        // chart EMA values are usable
   bool     emaBullish;      // chart EMA trend up (with the configured slope rule)
   bool     emaBearish;      // chart EMA trend down (with the configured slope rule)
   double   emaFastNow;      // fast EMA on last closed bar (shift 1)
   double   emaFastPrev;     // fast EMA on previous closed bar (shift 2)
   double   emaSlowNow;      // slow EMA on last closed bar (shift 1)
   double   emaSlowPrev;     // slow EMA on previous closed bar (shift 2)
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
   //|
   //| P2.5 ablation arms:
   //|   A  ABLATION_BASELINE             : ST flip + chart EMA trend filter, original v1.11 logic
   //|   B  ABLATION_ST_NO_ST_EXIT        : same entries as A (only exit logic differs in the EA)
   //|   C  ABLATION_EMA_CROSS_ONLY       : EMA20/50 cross only; SuperTrend is never consulted
   //|   D  ABLATION_EMA_CROSS_ST_FILTER  : EMA20/50 cross + SuperTrend direction agreement
   //|   E  ABLATION_ST_NO_EMA_NO_ST_EXIT : ST flip, chart EMA filter disabled
   //|   F  ABLATION_ST_NO_EMA_ST_EXIT    : same entries as E (only exit logic differs in the EA)
   static void Evaluate(const SignalInputs &in, ENUM_ENTRY_MODE mode,
                        bool hasPrevious, bool prevRawLong, bool prevRawShort,
                        SignalEvaluation &out)
     {
      out.firstObservation = !hasPrevious;

      const ENUM_ABLATION_MODE arm = in.ablation;
      const bool emaCrossArm = (arm == ABLATION_EMA_CROSS_ONLY || arm == ABLATION_EMA_CROSS_ST_FILTER);
      const bool useEmaFilter = (arm == ABLATION_BASELINE || arm == ABLATION_ST_NO_ST_EXIT);
      const bool useStDirFilter = (arm == ABLATION_EMA_CROSS_ST_FILTER);

      //--- Closed-bar EMA cross states (shift 2 -> shift 1 comparison, no look-ahead).
      const bool crossUp = (in.emaValid && in.emaFastPrev <= in.emaSlowPrev && in.emaFastNow > in.emaSlowNow);
      const bool crossDown = (in.emaValid && in.emaFastPrev >= in.emaSlowPrev && in.emaFastNow < in.emaSlowNow);

      if(emaCrossArm)
        {
         const bool stLongOK = (!useStDirFilter || (in.st.valid && in.st.dir == SMCTREND_DIR_BUY));
         const bool stShortOK = (!useStDirFilter || (in.st.valid && in.st.dir == SMCTREND_DIR_SELL));
         out.rawLong = (crossUp && stLongOK && in.htfLongOK && in.smcLongOK);
         out.rawShort = (crossDown && stShortOK && in.htfShortOK && in.smcShortOK);
        }
      else
        {
         // A/B keep the v1.11 EMA filter; E/F ignore the chart EMA filter completely.
         out.rawLong = (in.st.valid && in.st.dir == SMCTREND_DIR_BUY && (!useEmaFilter || in.emaBullish) &&
                        in.htfLongOK && in.smcLongOK);
         out.rawShort = (in.st.valid && in.st.dir == SMCTREND_DIR_SELL && (!useEmaFilter || in.emaBearish) &&
                         in.htfShortOK && in.smcShortOK);
        }

      //--- Why is a long not aligned? Used only for diagnostics.
      if(emaCrossArm)
        {
         if(!in.emaValid)
            out.longBlockReason = "EMA not ready";
         else if(!crossUp)
            out.longBlockReason = "EMA did not cross up";
         else if(useStDirFilter && !(in.st.valid && in.st.dir == SMCTREND_DIR_BUY))
            out.longBlockReason = "SuperTrend direction filter blocked";
         else if(!in.htfLongOK)
            out.longBlockReason = "HTF EMA filter blocked";
         else if(!in.smcLongOK)
            out.longBlockReason = "SMC filter blocked";
         else
            out.longBlockReason = "";
        }
      else
        {
         if(!in.st.valid || in.st.dir != SMCTREND_DIR_BUY)
            out.longBlockReason = "SuperTrend not bullish";
         else if(useEmaFilter && !in.emaBullish)
            out.longBlockReason = "EMA trend not bullish";
         else if(!in.htfLongOK)
            out.longBlockReason = "HTF EMA filter blocked";
         else if(!in.smcLongOK)
            out.longBlockReason = "SMC filter blocked";
         else
            out.longBlockReason = "";
        }

      //--- Why is a short not aligned? Used only for diagnostics.
      if(emaCrossArm)
        {
         if(!in.emaValid)
            out.shortBlockReason = "EMA not ready";
         else if(!crossDown)
            out.shortBlockReason = "EMA did not cross down";
         else if(useStDirFilter && !(in.st.valid && in.st.dir == SMCTREND_DIR_SELL))
            out.shortBlockReason = "SuperTrend direction filter blocked";
         else if(!in.htfShortOK)
            out.shortBlockReason = "HTF EMA filter blocked";
         else if(!in.smcShortOK)
            out.shortBlockReason = "SMC filter blocked";
         else
            out.shortBlockReason = "";
        }
      else
        {
         if(!in.st.valid || in.st.dir != SMCTREND_DIR_SELL)
            out.shortBlockReason = "SuperTrend not bearish";
         else if(useEmaFilter && !in.emaBearish)
            out.shortBlockReason = "EMA trend not bearish";
         else if(!in.htfShortOK)
            out.shortBlockReason = "HTF EMA filter blocked";
         else if(!in.smcShortOK)
            out.shortBlockReason = "SMC filter blocked";
         else
            out.shortBlockReason = "";
        }

      out.longTrigger = false;
      out.shortTrigger = false;
      if(!hasPrevious)
         return; // never trade on the first observation after attach

      if(emaCrossArm)
        {
         // C/D: the closed-bar cross itself is the trigger (filters already in rawLong/rawShort).
         out.longTrigger  = out.rawLong;
         out.shortTrigger = out.rawShort;
        }
      else if(mode == ENTRY_FLIP_ONLY)
        {
         // A/B (useEmaFilter=true) reproduce v1.11 exactly; E/F omit the EMA filter.
         out.longTrigger  = in.st.valid && in.st.flipUp && (!useEmaFilter || in.emaBullish) &&
                            in.htfLongOK && in.smcLongOK;
         out.shortTrigger = in.st.valid && in.st.flipDown && (!useEmaFilter || in.emaBearish) &&
                            in.htfShortOK && in.smcShortOK;
        }
      else // ENTRY_SETUP_EDGE
        {
         out.longTrigger  = out.rawLong  && !prevRawLong;
         out.shortTrigger = out.rawShort && !prevRawShort;
        }
     }
  };

#endif // SMCTREND_SIGNALENGINE_MQH
