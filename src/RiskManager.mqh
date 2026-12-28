//+------------------------------------------------------------------+
//| RiskManager.mqh                                                  |
//| Stop-loss / take-profit protection and position sizing           |
//+------------------------------------------------------------------+
#ifndef SMCTREND_RISKMANAGER_MQH
#define SMCTREND_RISKMANAGER_MQH

#include "Types.mqh"

class CRiskManager
  {
private:
   //--- True for finite, strictly positive values.
   static bool IsPositiveFinite(const double value)
     {
      return(MathIsValidNumber(value) && value > 0.0);
     }

   //--- Snap an absolute price to a tick-size grid.
   //--- roundUp=true  -> ceil to tick, roundUp=false -> floor to tick.
   //--- The small tolerance only absorbs binary floating-point noise on
   //--- grid boundaries (e.g. 149.969 / 0.001 = 149968.99999999997).
   static double SnapPriceToTick(const double price, const double tickSize, const bool roundUp)
     {
      double ratio = price / tickSize;
      double tolerance = 1e-9 * MathMax(1.0, MathAbs(ratio));
      double index = 0.0;
      if(roundUp)
         index = MathCeil(ratio - tolerance);
      else
         index = MathFloor(ratio + tolerance);
      return(index * tickSize);
     }

public:
   //--- Floor lots to SYMBOL_VOLUME_STEP without ever exceeding the request
   //--- or SYMBOL_VOLUME_MAX. Returns 0.0 when the result is invalid or
   //--- below SYMBOL_VOLUME_MIN.
   static double NormalizeVolumeDown(const string symbol, double lots)
     {
      if(symbol == "")
         return(0.0);
      if(!IsPositiveFinite(lots))
         return(0.0);

      double step   = SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP);
      double volMin = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN);
      double volMax = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX);
      if(!IsPositiveFinite(step) || !IsPositiveFinite(volMin) || !IsPositiveFinite(volMax))
         return(0.0);

      double maxSteps = MathFloor(volMax / step + 1e-9);
      double steps = MathFloor(lots / step + 1e-9);
      if(!MathIsValidNumber(maxSteps) || !MathIsValidNumber(steps))
         return(0.0);
      if(maxSteps < 1.0)
         return(0.0);
      if(steps > maxSteps)
         steps = maxSteps;
      if(steps < 1.0)
         return(0.0);

      double volume = NormalizeDouble(steps * step, 8);
      if(!IsPositiveFinite(volume))
         return(0.0);
      if(volume < volMin - 1e-9)
         return(0.0);
      if(volume > volMax + 1e-9)
         return(0.0);
      return(volume);
     }

   //--- Compute final SL/TP prices and their actual aligned distances.
   //--- BUY entry reference: passed entryPrice if > 0, otherwise tick.ask.
   //--- SELL entry reference: passed entryPrice if > 0, otherwise tick.bid.
   //--- minDist = (ask - bid) + stopsLevel * _Point + _Point, always taken
   //--- from the latest tick, also when a custom entryPrice is supplied.
   //--- SL is aligned away from entry (BUY: floor, SELL: ceil); TP is aligned
   //--- away from entry (BUY: ceil, SELL: floor), then normalized to the
   //--- symbol's SYMBOL_DIGITS.
   //--- Returned slDistance/tpDistance are |finalPrice - entry| and must be
   //--- used for sizing. reason is "" on success, short identifier on failure.
   static bool ComputeStops(const string symbol, int direction, double entryPrice, double atr,
                            const ProtectionSpec &spec, double &sl, double &tp,
                            double &slDistance, double &tpDistance, string &reason)
     {
      sl = 0.0;
      tp = 0.0;
      slDistance = 0.0;
      tpDistance = 0.0;
      reason = "";

      if(symbol == "")
        {
         reason = "empty_symbol";
         return(false);
        }
      if(direction != SMCTREND_DIR_BUY && direction != SMCTREND_DIR_SELL)
        {
         reason = "invalid_direction";
         return(false);
        }
      if(!MathIsValidNumber(entryPrice))
        {
         reason = "invalid_entry_price";
         return(false);
        }

      double point = _Point;
      if(!IsPositiveFinite(point))
        {
         reason = "invalid_point";
         return(false);
        }
      double tickSize = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE);
      if(!IsPositiveFinite(tickSize))
        {
         reason = "invalid_tick_size";
         return(false);
        }
      long digitsRaw = SymbolInfoInteger(symbol, SYMBOL_DIGITS);
      if(digitsRaw < 0 || digitsRaw > 8)
        {
         reason = "invalid_digits";
         return(false);
        }
      int digits = (int)digitsRaw;

      MqlTick tick;
      ZeroMemory(tick);
      if(!SymbolInfoTick(symbol, tick))
        {
         reason = "tick_unavailable";
         return(false);
        }
      if(!IsPositiveFinite(tick.ask) || !IsPositiveFinite(tick.bid) || tick.ask < tick.bid)
        {
         reason = "invalid_tick";
         return(false);
        }

      long stopsRaw = SymbolInfoInteger(symbol, SYMBOL_TRADE_STOPS_LEVEL);
      double stopsPoints = (double)stopsRaw;
      if(!MathIsValidNumber(stopsPoints) || stopsPoints < 0.0)
         stopsPoints = 0.0;

      double spread = tick.ask - tick.bid;
      double minDist = spread + stopsPoints * point + point;
      if(!IsPositiveFinite(minDist))
        {
         reason = "invalid_min_distance";
         return(false);
        }

      double entry = (direction == SMCTREND_DIR_BUY) ? tick.ask : tick.bid;
      if(entryPrice > 0.0)
         entry = entryPrice;
      if(!IsPositiveFinite(entry))
        {
         reason = "invalid_entry_price";
         return(false);
        }

      //--- Initial SL distance
      double stopDist = 0.0;
      if(spec.slMode == SL_MODE_ATR_MULTIPLIER)
        {
         if(!IsPositiveFinite(atr) || !IsPositiveFinite(spec.slAtrMultiplier))
           {
            reason = "invalid_atr_sl";
            return(false);
           }
         stopDist = atr * spec.slAtrMultiplier;
        }
      else if(spec.slMode == SL_MODE_FIXED_POINTS)
        {
         if(spec.slFixedPoints <= 0)
           {
            reason = "invalid_sl_points";
            return(false);
           }
         stopDist = (double)spec.slFixedPoints * point;
        }
      else
        {
         reason = "invalid_sl_mode";
         return(false);
        }
      if(!IsPositiveFinite(stopDist))
        {
         reason = "invalid_sl_distance";
         return(false);
        }
      if(stopDist < minDist)
         stopDist = minDist;

      //--- Initial TP distance; RR uses the final (post-widening) SL distance
      double targetDist = 0.0;
      if(spec.tpMode == TP_MODE_RR_RATIO)
        {
         if(!IsPositiveFinite(spec.tpRiskReward))
           {
            reason = "invalid_tp_rr";
            return(false);
           }
         targetDist = stopDist * spec.tpRiskReward;
        }
      else if(spec.tpMode == TP_MODE_ATR_MULTIPLIER)
        {
         if(!IsPositiveFinite(atr) || !IsPositiveFinite(spec.tpAtrMultiplier))
           {
            reason = "invalid_atr_tp";
            return(false);
           }
         targetDist = atr * spec.tpAtrMultiplier;
        }
      else if(spec.tpMode == TP_MODE_FIXED_POINTS)
        {
         if(spec.tpFixedPoints <= 0)
           {
            reason = "invalid_tp_points";
            return(false);
           }
         targetDist = (double)spec.tpFixedPoints * point;
        }
      else
        {
         reason = "invalid_tp_mode";
         return(false);
        }
      if(!IsPositiveFinite(targetDist))
        {
         reason = "invalid_tp_distance";
         return(false);
        }
      if(targetDist < minDist)
         targetDist = minDist;

      double finalSl = 0.0;
      double finalTp = 0.0;
      if(direction == SMCTREND_DIR_BUY)
        {
         double rawSl = entry - stopDist;
         double rawTp = entry + targetDist;
         if(!IsPositiveFinite(rawSl))
           {
            reason = "sl_non_positive";
            return(false);
           }
         if(!IsPositiveFinite(rawTp))
           {
            reason = "tp_non_positive";
            return(false);
           }
         //--- Align away from entry: floor the SL, ceil the TP.
         finalSl = SnapPriceToTick(rawSl, tickSize, false);
         finalTp = SnapPriceToTick(rawTp, tickSize, true);
        }
      else
        {
         double rawSl = entry + stopDist;
         double rawTp = entry - targetDist;
         if(!IsPositiveFinite(rawSl))
           {
            reason = "sl_non_positive";
            return(false);
           }
         if(!IsPositiveFinite(rawTp))
           {
            reason = "tp_non_positive";
            return(false);
           }
         //--- Align away from entry: ceil the SL, floor the TP.
         finalSl = SnapPriceToTick(rawSl, tickSize, true);
         finalTp = SnapPriceToTick(rawTp, tickSize, false);
        }

      finalSl = NormalizeDouble(finalSl, digits);
      finalTp = NormalizeDouble(finalTp, digits);
      if(!IsPositiveFinite(finalSl))
        {
         reason = "non_positive_sl";
         return(false);
        }
      if(!IsPositiveFinite(finalTp))
        {
         reason = "non_positive_tp";
         return(false);
        }

      double finalSlDist = 0.0;
      double finalTpDist = 0.0;
      if(direction == SMCTREND_DIR_BUY)
        {
         finalSlDist = entry - finalSl;
         finalTpDist = finalTp - entry;
        }
      else
        {
         finalSlDist = finalSl - entry;
         finalTpDist = entry - finalTp;
        }
      if(!IsPositiveFinite(finalSlDist))
        {
         reason = "invalid_final_sl_distance";
         return(false);
        }
      if(!IsPositiveFinite(finalTpDist))
        {
         reason = "invalid_final_tp_distance";
         return(false);
        }

      sl = finalSl;
      tp = finalTp;
      slDistance = finalSlDist;
      tpDistance = finalTpDist;
      reason = "";
      return(true);
     }

   //--- Compute final lots, actual risk money and reason.
   //--- remainingLotCapacity < 0 means no total-volume cap; otherwise it is
   //--- floored to the volume step and applied as the maximum new lots.
   //--- spec.maxTotalLots / spec.maxPositions are deliberately not used here:
   //--- the caller converts maxTotalLots and current EA volume into
   //--- remainingLotCapacity before calling.
   //--- Margin is checked with OrderCalcMargin(orderType, symbol, lots,
   //--- entryPrice, margin); lots are reduced by one step until the margin
   //--- fits freeMargin, fits the optional EA-owned margin cap
   //--- (spec.ownMarginUsed + margin <= equity * spec.maxMarginUsagePct / 100),
   //--- or the result would fall below SYMBOL_VOLUME_MIN.
   static bool ComputeLots(const string symbol, int direction, double entryPrice, double slDistance,
                           double equity, double freeMargin, double remainingLotCapacity,
                           const SizingSpec &spec, double &lots, double &riskMoney, string &reason)
     {
      lots = 0.0;
      riskMoney = 0.0;
      reason = "";

      if(symbol == "")
        {
         reason = "empty_symbol";
         return(false);
        }
      ENUM_ORDER_TYPE orderType = ORDER_TYPE_BUY;
      if(direction == SMCTREND_DIR_BUY)
         orderType = ORDER_TYPE_BUY;
      else if(direction == SMCTREND_DIR_SELL)
         orderType = ORDER_TYPE_SELL;
      else
        {
         reason = "invalid_direction";
         return(false);
        }
      if(!IsPositiveFinite(entryPrice))
        {
         reason = "invalid_entry_price";
         return(false);
        }
      if(!IsPositiveFinite(slDistance))
        {
         reason = "invalid_sl_distance";
         return(false);
        }
      if(!IsPositiveFinite(equity))
        {
         reason = "invalid_equity";
         return(false);
        }
      if(!MathIsValidNumber(freeMargin) || freeMargin < 0.0)
        {
         reason = "invalid_free_margin";
         return(false);
        }
      if(!MathIsValidNumber(remainingLotCapacity))
        {
         reason = "invalid_lot_capacity";
         return(false);
        }
      if(spec.maxMarginUsagePct < 0.0 || spec.maxMarginUsagePct > 100.0 ||
         !MathIsValidNumber(spec.maxMarginUsagePct))
        {
         reason = "invalid_margin_cap";
         return(false);
        }
      if(spec.maxMarginUsagePct > 0.0 &&
         (spec.ownMarginUsed < 0.0 || !MathIsValidNumber(spec.ownMarginUsed)))
        {
         reason = "invalid_own_margin";
         return(false);
        }

      double step      = SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP);
      double volMin    = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN);
      double volMax    = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX);
      double tickSize  = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE);
      double tickValue = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_VALUE);
      if(!IsPositiveFinite(step) || !IsPositiveFinite(volMin) || !IsPositiveFinite(volMax))
        {
         reason = "invalid_volume_limits";
         return(false);
        }
      if(!IsPositiveFinite(tickSize) || !IsPositiveFinite(tickValue))
        {
         reason = "invalid_tick_data";
         return(false);
        }

      //--- Loss per 1.0 lot at the final SL distance (account currency)
      double lossPerLot = slDistance / tickSize * tickValue;
      if(!IsPositiveFinite(lossPerLot))
        {
         reason = "invalid_loss_per_lot";
         return(false);
        }

      double minSteps = MathCeil(volMin / step - 1e-9);
      double maxSteps = MathFloor(volMax / step + 1e-9);
      if(minSteps < 1.0)
         minSteps = 1.0;
      if(!MathIsValidNumber(minSteps) || !MathIsValidNumber(maxSteps))
        {
         reason = "invalid_volume_limits";
         return(false);
        }
      if(minSteps > 1e12 || maxSteps > 1e12 || maxSteps < minSteps)
        {
         reason = "invalid_volume_limits";
         return(false);
        }

      //--- Broker maximum and optional total-volume capacity (both in steps)
      double capSteps = maxSteps;
      if(remainingLotCapacity >= 0.0)
        {
         double remainingSteps = MathFloor(remainingLotCapacity / step + 1e-9);
         if(!MathIsValidNumber(remainingSteps) || remainingSteps < minSteps)
           {
            reason = "exceeds_lot_capacity";
            return(false);
           }
         if(remainingSteps < capSteps)
            capSteps = remainingSteps;
        }

      double candidateSteps = 0.0;
      if(spec.riskMode == RISK_MODE_PERCENT_EQUITY)
        {
         if(!IsPositiveFinite(spec.riskPercent))
           {
            reason = "invalid_risk_percent";
            return(false);
           }
         double riskBudget = equity * spec.riskPercent / 100.0;
         if(!IsPositiveFinite(riskBudget))
           {
            reason = "invalid_risk_budget";
            return(false);
           }
         double rawLots = riskBudget / lossPerLot;
         if(!IsPositiveFinite(rawLots))
           {
            reason = "invalid_raw_lots";
            return(false);
           }
         candidateSteps = MathFloor(rawLots / step + 1e-9);
         if(!MathIsValidNumber(candidateSteps))
           {
            reason = "invalid_raw_lots";
            return(false);
           }
         if(candidateSteps > capSteps)
            candidateSteps = capSteps;
        if(candidateSteps < minSteps)
          {
           if(!spec.allowMinLotOverRisk)
             {
              reason = "below_min_lot";
              return(false);
             }
           // Probe mode: risk budget is below one broker step. Open the smallest
           // tradable volume (still subject to capacity/margin caps) so the
           // expectancy sample can recover. Reported risk uses actual lots.
           candidateSteps = minSteps;
          }
       }
      else if(spec.riskMode == RISK_MODE_FIXED_LOT)
        {
         if(!IsPositiveFinite(spec.fixedLots))
           {
            reason = "invalid_fixed_lots";
            return(false);
           }
         double normalizedFixed = NormalizeVolumeDown(symbol, spec.fixedLots);
         if(!IsPositiveFinite(normalizedFixed))
           {
            reason = "fixed_lots_below_min";
            return(false);
           }
         candidateSteps = MathFloor(normalizedFixed / step + 1e-9);
         if(!MathIsValidNumber(candidateSteps))
           {
            reason = "invalid_raw_lots";
            return(false);
           }
         if(candidateSteps > capSteps)
            candidateSteps = capSteps;
         if(candidateSteps < minSteps)
           {
            reason = "below_min_lot";
            return(false);
           }
        }
      else
        {
         reason = "invalid_risk_mode";
         return(false);
        }

      //--- Optional cap on total margin used by EA-owned positions.
      //--- marginAllowance < 0 means the cap is disabled.
      double marginAllowance = -1.0;
      if(spec.maxMarginUsagePct > 0.0)
        {
         double capMoney = equity * spec.maxMarginUsagePct / 100.0;
         marginAllowance = capMoney - spec.ownMarginUsed;
         if(marginAllowance < 0.0)
            marginAllowance = 0.0;
        }

      //--- Margin check: step down one volume step at a time.
      double finalLots = 0.0;
      bool blockedByCap = false;
      while(candidateSteps >= minSteps)
        {
         double testLots = NormalizeDouble(candidateSteps * step, 8);
         if(!IsPositiveFinite(testLots))
           {
            reason = "invalid_lots";
            return(false);
           }
         double margin = 0.0;
         if(!OrderCalcMargin(orderType, symbol, testLots, entryPrice, margin))
           {
            reason = "margin_calc_failed";
            return(false);
           }
         if(!MathIsValidNumber(margin) || margin < 0.0)
           {
            reason = "invalid_margin";
            return(false);
           }
         bool fitsFree = (margin <= freeMargin + 1e-9);
         bool fitsCap = (marginAllowance < 0.0 || margin <= marginAllowance + 1e-9);
         if(fitsFree && fitsCap)
           {
            finalLots = testLots;
            break;
           }
         if(!fitsCap)
            blockedByCap = true;
         candidateSteps -= 1.0;
        }
      if(!IsPositiveFinite(finalLots))
        {
         if(marginAllowance >= 0.0 && blockedByCap)
            reason = "insufficient_margin_cap";
         else
            reason = "insufficient_free_margin";
         return(false);
        }

      double actualRisk = lossPerLot * finalLots;
      if(!IsPositiveFinite(actualRisk))
        {
         reason = "invalid_risk_money";
         return(false);
        }

      lots = finalLots;
      riskMoney = actualRisk;
      reason = "";
      return(true);
     }
  };

#endif // SMCTREND_RISKMANAGER_MQH
//+------------------------------------------------------------------+
