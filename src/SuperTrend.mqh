//+------------------------------------------------------------------+
//| SuperTrend.mqh                                                   |
//| EA-native SuperTrend (standard ATR / Wilder RMA version)         |
//| Reference: docs/STRATEGY_SPEC.md section 3.1                    |
//+------------------------------------------------------------------+
#ifndef SMCTREND_SUPERTREND_MQH
#define SMCTREND_SUPERTREND_MQH

#include "Types.mqh"

class CSuperTrend
  {
private:
   // Reject NaN, +/-Inf, non-positive prices and EMPTY_VALUE-like sentinels.
   static bool IsValidPrice(const double price)
     {
      if(!MathIsValidNumber(price))
         return false;
      if(price <= 0.0)
         return false;
      if(price == EMPTY_VALUE || price >= 1.0e300)
         return false;
      return true;
     }

   static bool IsValidBar(const MqlRates &bar)
     {
      if(!IsValidPrice(bar.high) || !IsValidPrice(bar.low) || !IsValidPrice(bar.close))
         return false;
      if(bar.high < bar.low)
         return false;
      return true;
     }

   static bool IsValidInputs(const MqlRates &rates[], const int n, const int atrPeriod,
                             const double multiplier, const ENUM_ST_SOURCE source)
     {
      if(atrPeriod < 1)
         return false;
      if(!MathIsValidNumber(multiplier) || multiplier <= 0.0)
         return false;
      if(source != ST_SOURCE_HL2 && source != ST_SOURCE_CLOSE)
         return false;
      if(n <= 0)
         return false;
      // Minimum length: atrPeriod seed bars + i0 state + at least one post-seed bar.
      // Use long arithmetic to avoid int overflow on hostile atrPeriod values.
      if((long)atrPeriod + 2 > (long)n)
         return false;
      for(int i = 0; i < n; i++)
        {
         if(!IsValidBar(rates[i]))
            return false;
        }
      return true;
     }

   static void ClearOutputs(double &atrOut[], double &lineOut[], int &dirOut[])
     {
      ArrayResize(atrOut, 0);
      ArrayResize(lineOut, 0);
      ArrayResize(dirOut, 0);
     }

public:
   // rates: oldest -> newest (non-series), size n. Outputs resized to n (non-series).
   static bool Calculate(const MqlRates &rates[], int atrPeriod, double multiplier, ENUM_ST_SOURCE source,
                         double &atrOut[], double &lineOut[], int &dirOut[])
     {
      const int n = ArraySize(rates);
      if(!IsValidInputs(rates, n, atrPeriod, multiplier, source))
        {
         ClearOutputs(atrOut, lineOut, dirOut);
         return false;
        }

      if(ArrayResize(atrOut, n) != n || ArrayResize(lineOut, n) != n || ArrayResize(dirOut, n) != n)
        {
         ClearOutputs(atrOut, lineOut, dirOut);
         return false;
        }
      // Outputs are always chronological (non-series), regardless of caller flags.
      ArraySetAsSeries(atrOut, false);
      ArraySetAsSeries(lineOut, false);
      ArraySetAsSeries(dirOut, false);

      // Warm-up (i < i0): atr = 0, line = 0, dir = 0.
      ArrayInitialize(atrOut, 0.0);
      ArrayInitialize(lineOut, 0.0);
      ArrayInitialize(dirOut, 0);

      const int i0 = atrPeriod - 1;
      const double periodD = (double)atrPeriod;

      // 1) True Range. TR[0] = high[0] - low[0]; for i > 0:
      //    TR[i] = max(high-low, |high-prevClose|, |low-prevClose|).
      // 2) Wilder ATR seed: ATR[i0] = average(TR[0..i0]).
      double trSum = 0.0;
      for(int i = 0; i <= i0; i++)
        {
         double tr = rates[i].high - rates[i].low;
         if(i > 0)
           {
            const double prevClose = rates[i - 1].close;
            const double up = MathAbs(rates[i].high - prevClose);
            const double dn = MathAbs(rates[i].low - prevClose);
            if(up > tr)
               tr = up;
            if(dn > tr)
               tr = dn;
           }
         trSum += tr;
        }
      double atr = trSum / periodD;
      atrOut[i0] = atr;

      // Wilder smoothing (RMA): ATR[i] = (ATR[i-1]*(period-1) + TR[i]) / period.
      for(int i = i0 + 1; i < n; i++)
        {
         const double prevClose = rates[i - 1].close;
         double tr = rates[i].high - rates[i].low;
         const double up = MathAbs(rates[i].high - prevClose);
         const double dn = MathAbs(rates[i].low - prevClose);
         if(up > tr)
            tr = up;
         if(dn > tr)
            tr = dn;
         atr = (atr * (periodD - 1.0) + tr) / periodD;
         atrOut[i] = atr;
        }

      // 3) Basic/final bands and direction.
      //    At i0: dir = -1, finalUpper = basicUpper, finalLower = basicLower, line = finalUpper.
      //    For i > i0:
      //      finalUpper = basicUpper; if (!(basicUpper < finalUpper[i-1] || close[i-1] > finalUpper[i-1]))
      //                      finalUpper = finalUpper[i-1];
      //      finalLower = basicLower; if (!(basicLower > finalLower[i-1] || close[i-1] < finalLower[i-1]))
      //                      finalLower = finalLower[i-1];
      //      flip to +1 when dir[i-1] == -1 && close[i] > finalUpper;
      //      flip to -1 when dir[i-1] == +1 && close[i] < finalLower;
      //      line = (dir == +1) ? finalLower : finalUpper.
      double finalUpper = 0.0;
      double finalLower = 0.0;
      int dir = SMCTREND_DIR_NONE;

      for(int i = i0; i < n; i++)
        {
         double src = rates[i].close;
         if(source == ST_SOURCE_HL2)
            src = (rates[i].high + rates[i].low) * 0.5;
         const double basicUpper = src + multiplier * atrOut[i];
         const double basicLower = src - multiplier * atrOut[i];
         if(!MathIsValidNumber(basicUpper) || !MathIsValidNumber(basicLower))
           {
            ClearOutputs(atrOut, lineOut, dirOut);
            return false;
           }

         double lineVal = 0.0;
         if(i == i0)
           {
            dir = SMCTREND_DIR_SELL;
            finalUpper = basicUpper;
            finalLower = basicLower;
            lineVal = finalUpper;
           }
         else
           {
            const double prevClose = rates[i - 1].close;
            const double prevUpper = finalUpper;
            const double prevLower = finalLower;

            double fu = basicUpper;
            if(!(basicUpper < prevUpper || prevClose > prevUpper))
               fu = prevUpper;
            double fl = basicLower;
            if(!(basicLower > prevLower || prevClose < prevLower))
               fl = prevLower;
            finalUpper = fu;
            finalLower = fl;

            const int prevDir = dir;
            const double closeNow = rates[i].close;
            if(prevDir == SMCTREND_DIR_SELL && closeNow > finalUpper)
               dir = SMCTREND_DIR_BUY;
            else if(prevDir == SMCTREND_DIR_BUY && closeNow < finalLower)
               dir = SMCTREND_DIR_SELL;

            lineVal = (dir == SMCTREND_DIR_BUY) ? finalLower : finalUpper;
           }

         lineOut[i] = lineVal;
         dirOut[i] = dir;
        }
      return true;
     }

   // Convenience: latest bar result. On failure returns false and res is neutralised.
   static bool GetLatest(const MqlRates &rates[], int atrPeriod, double multiplier, ENUM_ST_SOURCE source,
                         STResult &res)
     {
      res.valid = false;
      res.dir = SMCTREND_DIR_NONE;
      res.prevDir = SMCTREND_DIR_NONE;
      res.line = 0.0;
      res.atr = 0.0;
      res.flipUp = false;
      res.flipDown = false;

      double atrBuf[];
      double lineBuf[];
      int dirBuf[];
      if(!Calculate(rates, atrPeriod, multiplier, source, atrBuf, lineBuf, dirBuf))
         return false;

      const int n = ArraySize(dirBuf);
      if(n < 2)
         return false;

      const int lastDir = dirBuf[n - 1];
      const int prevDir = dirBuf[n - 2];
      // Both of the last two bars must be post-warm-up (dir != 0).
      if(lastDir == SMCTREND_DIR_NONE || prevDir == SMCTREND_DIR_NONE)
         return false;

      res.dir = lastDir;
      res.prevDir = prevDir;
      res.line = lineBuf[n - 1];
      res.atr = atrBuf[n - 1];
      res.flipUp = (lastDir == SMCTREND_DIR_BUY && prevDir == SMCTREND_DIR_SELL);
      res.flipDown = (lastDir == SMCTREND_DIR_SELL && prevDir == SMCTREND_DIR_BUY);
      res.valid = true;
      return true;
     }
  };

#endif // SMCTREND_SUPERTREND_MQH
