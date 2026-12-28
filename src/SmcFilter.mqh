//+------------------------------------------------------------------+
//| SmcFilter.mqh                                                    |
//| EA-native SMC confluence filter (Route A).                       |
//| Pure function over closed bars, oldest -> newest.                |
//| Authoritative algorithm: docs/STRATEGY_SPEC.md section 3.5.      |
//| This file never reads chart objects, files, inputs or indicators.|
//+------------------------------------------------------------------+
#ifndef SMCTREND_SMCFILTER_MQH
#define SMCTREND_SMCFILTER_MQH

#include "Types.mqh"

class CSmcFilter
  {
private:
   //--- Force a blocked result (invalid input / insufficient data).
   static void SetBlocked(SmcState &state)
     {
      state.valid               = false;
      state.bias                = 0;
      state.rangeHigh           = 0.0;
      state.rangeLow            = 0.0;
      state.equilibrium         = 0.0;
      state.discount            = false;
      state.premium             = false;
      state.bullZoneRetest      = false;
      state.bearZoneRetest      = false;
      state.bullInternalTrigger = false;
      state.bearInternalTrigger = false;
      state.longAllowed         = false;
      state.shortAllowed        = false;
     }

   //--- Neutral result for SMC_MODE_OFF: SMC disabled, both sides allowed.
   static void SetOff(SmcState &state)
     {
      SetBlocked(state);
      state.valid        = true;
      state.longAllowed  = true;
      state.shortAllowed = true;
     }

   //--- Swing high at p with strength s:
   //--- strictly greater than every high on the left, greater-or-equal on the right.
   static bool IsSwingHigh(const MqlRates &rates[], const int p, const int s)
     {
      double h = rates[p].high;
      for(int j = p - s; j <= p - 1; j++)
        {
         if(!(h > rates[j].high))
            return false;
        }
      for(int j = p + 1; j <= p + s; j++)
        {
         if(!(h >= rates[j].high))
            return false;
        }
      return true;
     }

   //--- Swing low at p with strength s:
   //--- strictly less than every low on the left, less-or-equal on the right.
   static bool IsSwingLow(const MqlRates &rates[], const int p, const int s)
     {
      double l = rates[p].low;
      for(int j = p - s; j <= p - 1; j++)
        {
         if(!(l < rates[j].low))
            return false;
        }
      for(int j = p + 1; j <= p + s; j++)
        {
         if(!(l <= rates[j].low))
            return false;
        }
      return true;
     }

   //--- Chronological structure state machine for one pivot strength.
   //--- Before judging bar k, the pivot at p = k - s becomes confirmed/active
   //--- (all smaller pivot indices were already processed on earlier bars).
   //--- A new confirmed pivot replaces the active unbroken level of the same
   //--- side. A close beyond the active level records a break, updates bias
   //--- and invalidates that level.
   static void ComputeStructure(const MqlRates &rates[], const int n, const int s,
                                int &biasOut, int &lastDirOut, int &lastIndexOut)
     {
      biasOut      = 0;
      lastDirOut   = 0;
      lastIndexOut = -1;

      bool   hasHigh    = false;
      bool   hasLow     = false;
      double activeHigh = 0.0;
      double activeLow  = 0.0;

      //--- k starts at 2*s: no pivot index >= s can be confirmed earlier.
      for(int k = 2 * s; k <= n - 1; k++)
        {
         int p = k - s;

         //--- Incorporate the pivot confirmed on this bar before judging k.
         if(IsSwingHigh(rates, p, s))
           {
            activeHigh = rates[p].high;
            hasHigh    = true;
           }
         if(IsSwingLow(rates, p, s))
           {
            activeLow = rates[p].low;
            hasLow    = true;
           }

         double c = rates[k].close;

         //--- Bullish break (evaluated first on a bar).
         if(hasHigh && c > activeHigh)
           {
            biasOut      = 1;
            lastDirOut   = 1;
            lastIndexOut = k;
            hasHigh      = false;
           }

         //--- Bearish break (evaluated second; it takes precedence for bias and
         //--- last-break fields if a pathological bar triggers both sides).
         if(hasLow && c < activeLow)
           {
            biasOut      = -1;
            lastDirOut   = -1;
            lastIndexOut = k;
            hasLow       = false;
           }
        }
     }

   //--- Zone retest validation (used for both order blocks and fair value gaps).
   //--- formation : formation bar index (formation <= n-1)
   //--- zoneBottom/zoneTop : zone edges (zoneBottom <= zoneTop)
   //--- suffixMinClose/suffixMaxClose : suffix min/max of close over [t, n-1]
   static bool ZoneRetestValid(const MqlRates &rates[], const int n, const int formation,
                               const double zoneBottom, const double zoneTop, const bool bullish,
                               const int retestBars,
                               const double &suffixMinClose[], const double &suffixMaxClose[])
     {
      //--- 1) Invalidation: any bar after formation closing beyond the far edge.
      //---    Bullish zone: close < zoneBottom; bearish zone: close > zoneTop.
      if(formation + 1 <= n - 1)
        {
         if(bullish)
           {
            if(suffixMinClose[formation + 1] < zoneBottom)
               return false;
           }
         else
           {
            if(suffixMaxClose[formation + 1] > zoneTop)
               return false;
           }
        }

      double lastClose = rates[n - 1].close;
      if(bullish)
        {
         if(lastClose < zoneBottom)
            return false;
        }
      else
        {
         if(lastClose > zoneTop)
            return false;
        }

      //--- 2) Retest window: the most recent retestBars bars, restricted to
      //---    bars strictly after the formation bar.
      if(retestBars <= 0)
         return false;

      int first = n - retestBars;
      if(first < formation + 1)
         first = formation + 1;
      if(first < 0)
         first = 0;
      if(first > n - 1)
         return false;

      for(int t = first; t <= n - 1; t++)
        {
         bool intersects = (rates[t].low <= zoneTop && rates[t].high >= zoneBottom);
         if(!intersects)
            continue;

         if(bullish)
           {
            if(rates[t].close >= zoneBottom && lastClose >= zoneBottom)
               return true;
           }
         else
           {
            if(rates[t].close <= zoneTop && lastClose <= zoneTop)
               return true;
           }
        }
      return false;
     }

public:
   //--- rates: oldest -> newest closed bars; atr: same length.
   //--- Returns true when the result is valid (including mode OFF).
   static bool Evaluate(const MqlRates &rates[], const double &atr[], const SmcConfig &cfg, SmcState &state)
     {
      //--- OFF: SMC disabled; never block trading because of SMC data/config.
      if(cfg.mode == SMC_MODE_OFF)
        {
         SetOff(state);
         return true;
        }

      //--- Unknown mode value.
      if(cfg.mode != SMC_MODE_BASIC && cfg.mode != SMC_MODE_STRICT)
        {
         SetBlocked(state);
         return false;
        }

      //--- Parameter validation.
      if(cfg.swingLookback < 1 || cfg.internalLookback < 1 || cfg.rangeLookback < 1 ||
         cfg.zoneLookback < 0 || cfg.retestBars < 0 || cfg.triggerBars < 0 ||
         !MathIsValidNumber(cfg.displacementAtr) || cfg.displacementAtr < 0.0)
        {
         SetBlocked(state);
         return false;
        }

      //--- Array / data sufficiency checks.
      int n = ArraySize(rates);
      if(n < 2 || ArraySize(atr) != n)
        {
         SetBlocked(state);
         return false;
        }

      //--- Each structure machine needs at least 2*strength+1 bars to confirm
      //--- its first pivot. Overflow-safe form of n >= 2*strength+1.
      if(cfg.swingLookback > (n - 1) / 2 || cfg.internalLookback > (n - 1) / 2)
        {
         SetBlocked(state);
         return false;
        }

      //--- OHLC sanity for every bar (no NaN / Inf; high must not be below low).
      for(int i = 0; i < n; i++)
        {
         if(!MathIsValidNumber(rates[i].open) || !MathIsValidNumber(rates[i].high) ||
            !MathIsValidNumber(rates[i].low)  || !MathIsValidNumber(rates[i].close) ||
            rates[i].high < rates[i].low)
           {
            SetBlocked(state);
            return false;
           }
        }

      //--- 1) Major structure bias.
      int majorBias      = 0;
      int majorLastDir   = 0;
      int majorLastIndex = -1;
      ComputeStructure(rates, n, cfg.swingLookback, majorBias, majorLastDir, majorLastIndex);

      //--- 2) Internal structure and recency trigger.
      int internalBias      = 0;
      int internalLastDir   = 0;
      int internalLastIndex = -1;
      ComputeStructure(rates, n, cfg.internalLookback, internalBias, internalLastDir, internalLastIndex);

      //--- Literal spec formula: lastInternalBreakIndex >= n-1-triggerBars.
      //--- triggerBars is validated >= 0 and n >= 2, so the subtraction cannot underflow.
      int triggerThreshold = n - 1 - cfg.triggerBars;
      bool bullInternalTrigger = (internalLastDir == 1 && internalLastIndex >= 0 && internalLastIndex >= triggerThreshold);
      bool bearInternalTrigger = (internalLastDir == -1 && internalLastIndex >= 0 && internalLastIndex >= triggerThreshold);

      //--- 3) Rolling premium / discount dealing range.
      //--- If rangeLookback > n the window is clipped to all available bars.
      int rangeStart = n - cfg.rangeLookback;
      if(rangeStart < 0)
         rangeStart = 0;

      double rangeHigh = rates[rangeStart].high;
      double rangeLow  = rates[rangeStart].low;
      for(int i = rangeStart + 1; i <= n - 1; i++)
        {
         if(rates[i].high > rangeHigh)
            rangeHigh = rates[i].high;
         if(rates[i].low < rangeLow)
            rangeLow = rates[i].low;
        }
      //--- Overflow-friendlier midpoint; identical to (high+low)/2 for normal prices.
      double equilibrium = rangeHigh * 0.5 + rangeLow * 0.5;
      double lastClose   = rates[n - 1].close;
      bool discount = (lastClose < equilibrium);
      bool premium  = (lastClose > equilibrium);

      //--- Suffix min/max of close for O(1) invalidation checks.
      double suffixMinClose[];
      double suffixMaxClose[];
      if(ArrayResize(suffixMinClose, n) != n || ArrayResize(suffixMaxClose, n) != n)
        {
         SetBlocked(state);
         return false;
        }
      suffixMinClose[n - 1] = lastClose;
      suffixMaxClose[n - 1] = lastClose;
      for(int t = n - 2; t >= 0; t--)
        {
         double c = rates[t].close;
         suffixMinClose[t] = (c < suffixMinClose[t + 1]) ? c : suffixMinClose[t + 1];
         suffixMaxClose[t] = (c > suffixMaxClose[t + 1]) ? c : suffixMaxClose[t + 1];
        }

      //--- 4) Zones (OB + FVG) and retest confirmation.
      //--- Flags are computed for BASIC and STRICT (diagnostics); only STRICT uses them.
      bool bullZoneRetest = false;
      bool bearZoneRetest = false;

      int zoneStart = n - 1 - cfg.zoneLookback;
      if(zoneStart < 0)
         zoneStart = 0;

      //--- Scan anchor i in [zoneStart, n-2]; formation index is j = i+1.
      for(int i = zoneStart; i <= n - 2; i++)
        {
         int j = i + 1;

         //--- Bullish order block: bearish bar i, displacement up through high[i].
         if(rates[i].close < rates[i].open && rates[j].close > rates[i].high)
           {
            double a = atr[j];
            if(MathIsValidNumber(a) && a > 0.0)
              {
               double disp = rates[j].close - rates[i].low;
               double need = cfg.displacementAtr * a;
               if(disp >= need && !bullZoneRetest &&
                  ZoneRetestValid(rates, n, j, rates[i].low, rates[i].high, true, cfg.retestBars,
                                  suffixMinClose, suffixMaxClose))
                  bullZoneRetest = true;
              }
           }

         //--- Bearish order block: bullish bar i, displacement down through low[i].
         if(rates[i].close > rates[i].open && rates[j].close < rates[i].low)
           {
            double a = atr[j];
            if(MathIsValidNumber(a) && a > 0.0)
              {
               double disp = rates[i].high - rates[j].close;
               double need = cfg.displacementAtr * a;
               if(disp >= need && !bearZoneRetest &&
                  ZoneRetestValid(rates, n, j, rates[i].low, rates[i].high, false, cfg.retestBars,
                                  suffixMinClose, suffixMaxClose))
                  bearZoneRetest = true;
              }
           }

         //--- FVGs need the third candle j and the first candle j-2 = i-1.
         if(i >= 1)
           {
            //--- Bullish FVG: low[j] > high[j-2]; zone [high[j-2], low[j]].
            if(rates[j].low > rates[i - 1].high)
              {
               if(!bullZoneRetest &&
                  ZoneRetestValid(rates, n, j, rates[i - 1].high, rates[j].low, true, cfg.retestBars,
                                  suffixMinClose, suffixMaxClose))
                  bullZoneRetest = true;
              }

            //--- Bearish FVG: high[j] < low[j-2]; zone [high[j], low[j-2]].
            if(rates[j].high < rates[i - 1].low)
              {
               if(!bearZoneRetest &&
                  ZoneRetestValid(rates, n, j, rates[j].high, rates[i - 1].low, false, cfg.retestBars,
                                  suffixMinClose, suffixMaxClose))
                  bearZoneRetest = true;
              }
           }
        }

      //--- 5) Publish state and apply the mode-specific decision.
      state.valid               = true;
      state.bias                = majorBias;
      state.rangeHigh           = rangeHigh;
      state.rangeLow            = rangeLow;
      state.equilibrium         = equilibrium;
      state.discount            = discount;
      state.premium             = premium;
      state.bullZoneRetest      = bullZoneRetest;
      state.bearZoneRetest      = bearZoneRetest;
      state.bullInternalTrigger = bullInternalTrigger;
      state.bearInternalTrigger = bearInternalTrigger;

      if(cfg.mode == SMC_MODE_STRICT)
        {
         state.longAllowed  = (majorBias == 1 && discount && bullZoneRetest && bullInternalTrigger);
         state.shortAllowed = (majorBias == -1 && premium && bearZoneRetest && bearInternalTrigger);
        }
      else
        {
         state.longAllowed  = (majorBias == 1 && discount);
         state.shortAllowed = (majorBias == -1 && premium);
        }

      return true;
     }
  };

#endif // SMCTREND_SMCFILTER_MQH
