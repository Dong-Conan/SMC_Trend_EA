//+------------------------------------------------------------------+
//| SMC_Trend_EA.mq5                                                 |
//| Closed-bar EMA + SuperTrend EA with optional EA-native SMC       |
//| confluence filter, risk-based sizing and a daily loss guard.     |
//| For research / demo testing only. No profit guarantee.           |
//+------------------------------------------------------------------+
#property copyright "SMC Trend EA"
#property version   "1.12"
#property description "SuperTrend + EMA trend EA with optional HTF EMA, native SMC filter, spread filter, risk sizing, position limits and daily loss guard."
#property description "Attach to one chart per symbol/timeframe. Only positions with InpMagicNumber are managed."

#include "Types.mqh"
#include "Inputs.mqh"
#include "SuperTrend.mqh"
#include "EmaTrend.mqh"
#include "SmcFilter.mqh"
#include "RiskManager.mqh"
#include "ExpectancySizer.mqh"
#include "DailyLossGuard.mqh"
#include "TradeExecutor.mqh"
#include "InstanceLock.mqh"
#include "Journal.mqh"
#include "SignalEngine.mqh"

//--- Module instances
CEmaTrend       g_emaChart;
CEmaTrend       g_emaHtf;
CDailyLossGuard g_daily;
CTradeExecutor  g_exec;
CInstanceLock   g_lock;
CJournal        g_log;
CExpectancySizer g_sizer;

//--- Runtime state owned by the lead/main integration
bool     g_isHedging         = true;
bool     g_firstEvalDone     = false;
bool     g_prevRawLong       = false;
bool     g_prevRawShort      = false;
bool     g_observerLogged    = false;
bool     g_dailyBlockedPrev  = false;
datetime g_lastClosedBar     = 0;
datetime g_lastEntryServerTime = 0;

//+------------------------------------------------------------------+
//| Small helpers                                                    |
//+------------------------------------------------------------------+
string DirText(const int dir)
  {
   if(dir == SMCTREND_DIR_BUY)
      return "bull";
   if(dir == SMCTREND_DIR_SELL)
      return "bear";
   return "none";
  }

string EmaText(const EmaTrendState &s)
  {
   if(!s.valid)
      return "not-ready";
   if(s.bullish)
      return "bull";
   if(s.bearish)
      return "bear";
   return "transition";
  }

string SmcText(const SmcState &s, const bool usable)
  {
   if(!usable || !s.valid)
      return "invalid";
   if(s.longAllowed && !s.shortAllowed)
      return "long-only";
   if(s.shortAllowed && !s.longAllowed)
      return "short-only";
   if(s.longAllowed && s.shortAllowed)
      return "both";
   return "neither";
  }

string OnOff(const bool v)
  {
   return (v ? "on" : "off");
  }

//+------------------------------------------------------------------+
//| P2.5 ablation arm helpers (trading behaviour only; no side effects) |
//+------------------------------------------------------------------+
bool IsStTriggerArm()
  {
   // A, B, E, F trade on SuperTrend flips; C/D trade on EMA20/50 crosses.
   return (InpAblationMode == ABLATION_BASELINE ||
           InpAblationMode == ABLATION_ST_NO_ST_EXIT ||
           InpAblationMode == ABLATION_ST_NO_EMA_NO_ST_EXIT ||
           InpAblationMode == ABLATION_ST_NO_EMA_ST_EXIT);
  }

bool StExitEnabled()
  {
   // Only A (v1.11 baseline) and F (ST flip without EMA filter) call the ST reversal exit.
   return (InpAblationMode == ABLATION_BASELINE ||
           InpAblationMode == ABLATION_ST_NO_EMA_ST_EXIT);
  }

//+------------------------------------------------------------------+
//| Minimum closed-bar history required by the enabled components    |
//+------------------------------------------------------------------+
int MinimumSignalBars()
  {
   int req = InpStAtrPeriod + 3;
   if(req < 100)
      req = 100;
   if(InpSmcMode != SMC_MODE_OFF)
     {
      int smcReq = 2 * InpSmcSwingLookback + 3;
      int r = 2 * InpSmcInternalLookback + 3;
      if(r > smcReq)
         smcReq = r;
      r = InpSmcRangeLookback + 2;
      if(r > smcReq)
         smcReq = r;
      r = InpSmcZoneLookback + 3;
      if(r > smcReq)
         smcReq = r;
      if(smcReq > req)
         req = smcReq;
     }
   return req;
  }

//+------------------------------------------------------------------+
//| Validate all inputs. Returns false with a human-readable reason. |
//+------------------------------------------------------------------+
bool ValidateInputs(string &reason)
  {
   //--- SuperTrend
   if(InpStPriceSource != ST_SOURCE_HL2 && InpStPriceSource != ST_SOURCE_CLOSE)
     { reason = "InpStPriceSource is not a supported value"; return false; }
   if(InpStAtrPeriod < 1)
     { reason = "InpStAtrPeriod must be >= 1"; return false; }
   if(InpStMultiplier <= 0.0)
     { reason = "InpStMultiplier must be > 0"; return false; }
   if(InpSignalHistoryBars < 1)
     { reason = "InpSignalHistoryBars must be >= 1"; return false; }

   //--- Chart EMA
   if(InpEmaFastPeriod < 1 || InpEmaSlowPeriod < 1)
     { reason = "EMA periods must be >= 1"; return false; }
   if(InpEmaFastPeriod == InpEmaSlowPeriod)
     { reason = "InpEmaFastPeriod and InpEmaSlowPeriod must differ"; return false; }

   //--- Entry / exits
   if(InpEntryMode != ENTRY_FLIP_ONLY && InpEntryMode != ENTRY_SETUP_EDGE)
     { reason = "InpEntryMode is not a supported value"; return false; }
   if((int)InpAblationMode < (int)ABLATION_BASELINE || (int)InpAblationMode > (int)ABLATION_ST_NO_EMA_ST_EXIT)
     { reason = "InpAblationMode must be in [0, 5]"; return false; }
   if(InpCooldownSeconds < 0)
     { reason = "InpCooldownSeconds must be >= 0"; return false; }

   //--- HTF trend filter
   if(InpHtfMode != HTF_FILTER_OFF && InpHtfMode != HTF_FILTER_EMA_TREND)
     { reason = "InpHtfMode is not a supported value"; return false; }
   if(InpHtfMode != HTF_FILTER_OFF)
     {
      if((int)InpHtfTimeframe <= (int)_Period)
        { reason = "InpHtfTimeframe must be strictly higher than the chart timeframe"; return false; }
      if(InpHtfFastPeriod < 1 || InpHtfSlowPeriod < 1)
        { reason = "HTF EMA periods must be >= 1"; return false; }
      if(InpHtfFastPeriod == InpHtfSlowPeriod)
        { reason = "InpHtfFastPeriod and InpHtfSlowPeriod must differ"; return false; }
     }

   //--- Spread filter
   if(InpMaxSpreadPoints < 0)
     { reason = "InpMaxSpreadPoints must be >= 0"; return false; }

   //--- SMC filter
   if(InpSmcMode != SMC_MODE_OFF && InpSmcMode != SMC_MODE_BASIC && InpSmcMode != SMC_MODE_STRICT)
     { reason = "InpSmcMode is not a supported value"; return false; }
   if(InpSmcMode != SMC_MODE_OFF)
     {
      if(InpSmcSwingLookback < 1 || InpSmcInternalLookback < 1)
        { reason = "SMC swing/internal lookbacks must be >= 1"; return false; }
      if(InpSmcRangeLookback < 2)
        { reason = "InpSmcRangeLookback must be >= 2"; return false; }
      if(InpSmcZoneLookback < 1 || InpSmcRetestBars < 1 || InpSmcTriggerBars < 1)
        { reason = "SMC zone lookback/retest/trigger bars must be >= 1"; return false; }
      if(InpSmcDisplacementAtr <= 0.0)
        { reason = "InpSmcDisplacementAtr must be > 0"; return false; }
     }

   //--- History must cover the enabled components
   if(InpSignalHistoryBars < MinimumSignalBars())
     {
      reason = StringFormat("InpSignalHistoryBars=%d is below the minimum %d required by the enabled components",
                            InpSignalHistoryBars, MinimumSignalBars());
      return false;
     }

   //--- Risk and limits
   if(InpRiskMode != RISK_MODE_FIXED_LOT && InpRiskMode != RISK_MODE_PERCENT_EQUITY)
     { reason = "InpRiskMode is not a supported value"; return false; }
   if(InpRiskMode == RISK_MODE_FIXED_LOT && InpFixedLots <= 0.0)
     { reason = "InpFixedLots must be > 0 when risk mode is fixed lot"; return false; }
   if(InpRiskMode == RISK_MODE_PERCENT_EQUITY && (InpRiskPercent <= 0.0 || InpRiskPercent > 100.0))
     { reason = "InpRiskPercent must be in (0, 100]"; return false; }
   if(!MathIsValidNumber(InpMaxMarginUsagePct) || InpMaxMarginUsagePct < 0.0 || InpMaxMarginUsagePct > 100.0)
     { reason = "InpMaxMarginUsagePct must be in [0, 100] (0 = off)"; return false; }
   if(InpExpectancyMinSamples < 0 || InpExpectancyMinSamples > 100000)
     { reason = "InpExpectancyMinSamples must be in [0, 100000]"; return false; }
   if(!MathIsValidNumber(InpExpectancyProbeRiskPct) || InpExpectancyProbeRiskPct <= 0.0 || InpExpectancyProbeRiskPct > 100.0)
     { reason = "InpExpectancyProbeRiskPct must be in (0, 100]"; return false; }
   if(InpMaxTotalLots < 0.0)
     { reason = "InpMaxTotalLots must be >= 0 (0 = unlimited)"; return false; }
   if(InpMaxPositionsPerSymbol < 1 || InpMaxPositionsPerSymbol > 100)
     { reason = "InpMaxPositionsPerSymbol must be in [1, 100]"; return false; }
   if(InpUseDailyLossLimit && (InpDailyLossLimitPct <= 0.0 || InpDailyLossLimitPct > 100.0))
     { reason = "InpDailyLossLimitPct must be in (0, 100]"; return false; }

   //--- Stops and targets
   if(InpSlMode != SL_MODE_ATR_MULTIPLIER && InpSlMode != SL_MODE_FIXED_POINTS)
     { reason = "InpSlMode is not a supported value"; return false; }
   if(InpSlMode == SL_MODE_ATR_MULTIPLIER && InpSlAtrMultiplier <= 0.0)
     { reason = "InpSlAtrMultiplier must be > 0"; return false; }
   if(InpSlMode == SL_MODE_FIXED_POINTS && InpSlFixedPoints <= 0)
     { reason = "InpSlFixedPoints must be > 0"; return false; }
   if(InpTpMode != TP_MODE_RR_RATIO && InpTpMode != TP_MODE_ATR_MULTIPLIER && InpTpMode != TP_MODE_FIXED_POINTS)
     { reason = "InpTpMode is not a supported value"; return false; }
   if(InpTpMode == TP_MODE_RR_RATIO && InpTpRiskReward <= 0.0)
     { reason = "InpTpRiskReward must be > 0"; return false; }
   if(InpTpMode == TP_MODE_ATR_MULTIPLIER && InpTpAtrMultiplier <= 0.0)
     { reason = "InpTpAtrMultiplier must be > 0"; return false; }
   if(InpTpMode == TP_MODE_FIXED_POINTS && InpTpFixedPoints <= 0)
     { reason = "InpTpFixedPoints must be > 0"; return false; }

   //--- Execution
   if(InpMagicNumber <= 0)
     { reason = "InpMagicNumber must be > 0"; return false; }
   if(InpSlippagePoints < 0)
     { reason = "InpSlippagePoints must be >= 0"; return false; }
   if(InpMaxRetries < 0 || InpMaxRetries > 10)
     { reason = "InpMaxRetries must be in [0, 10]"; return false; }
   if(InpEnableChartLock && InpLockTimeoutSeconds < 3)
     { reason = "InpLockTimeoutSeconds must be >= 3 when the chart lock is enabled"; return false; }

   reason = "";
   return true;
  }

ProtectionSpec MakeProtectionSpec()
  {
   ProtectionSpec p;
   p.slMode         = InpSlMode;
   p.slAtrMultiplier = InpSlAtrMultiplier;
   p.slFixedPoints  = InpSlFixedPoints;
   p.tpMode         = InpTpMode;
   p.tpRiskReward   = InpTpRiskReward;
   p.tpAtrMultiplier = InpTpAtrMultiplier;
   p.tpFixedPoints  = InpTpFixedPoints;
   return p;
  }

SizingSpec MakeSizingSpec()
  {
   SizingSpec s;
   s.riskMode      = InpRiskMode;
   s.riskPercent   = InpRiskPercent;
   s.fixedLots     = InpFixedLots;
   s.maxTotalLots  = InpMaxTotalLots;
   s.maxPositions  = InpMaxPositionsPerSymbol;
   s.maxMarginUsagePct = InpMaxMarginUsagePct;
   s.ownMarginUsed = 0.0;
   s.allowMinLotOverRisk = false;
   return s;
  }

SmcConfig MakeSmcConfig()
  {
   SmcConfig c;
   c.mode            = InpSmcMode;
   c.swingLookback   = InpSmcSwingLookback;
   c.internalLookback = InpSmcInternalLookback;
   c.rangeLookback   = InpSmcRangeLookback;
   c.zoneLookback    = InpSmcZoneLookback;
   c.retestBars      = InpSmcRetestBars;
   c.triggerBars     = InpSmcTriggerBars;
   c.displacementAtr = InpSmcDisplacementAtr;
   return c;
  }

//+------------------------------------------------------------------+
//| Close all own positions on the current symbol for one side.      |
//+------------------------------------------------------------------+
void CloseOwnDirection(const ENUM_POSITION_TYPE posType, const string reason)
  {
   int filter = (int)posType;
   if(!g_exec.HasPosition(_Symbol, InpMagicNumber, filter))
      return;

   int before = g_exec.CountPositions(_Symbol, InpMagicNumber, filter);
   string err = "";
   int closed = g_exec.ClosePositions(_Symbol, InpMagicNumber, filter, err);
   if(closed > 0)
      g_log.Trade("CLOSE", StringFormat("reason=%s type=%s closed=%d", reason,
                                        (posType == POSITION_TYPE_BUY ? "BUY" : "SELL"), closed));

   if(g_exec.HasPosition(_Symbol, InpMagicNumber, filter))
      g_log.Error("EXIT", StringFormat("close incomplete reason=%s type=%s before=%d closed=%d err=%s",
                                       reason, (posType == POSITION_TYPE_BUY ? "BUY" : "SELL"),
                                       before, closed, err));
  }

//+------------------------------------------------------------------+
//| Close every position owned by this EA (all symbols) on emergency.|
//+------------------------------------------------------------------+
void CloseAllOwnPositions(const string reason)
  {
   string symbols[];
   int count = 0;
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(PositionGetInteger(POSITION_MAGIC) != InpMagicNumber)
         continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      bool exists = false;
      for(int j = 0; j < count; j++)
        {
         if(symbols[j] == sym)
           {
            exists = true;
            break;
           }
        }
      if(!exists)
        {
         ArrayResize(symbols, count + 1);
         symbols[count] = sym;
         count++;
        }
     }

   for(int i = 0; i < count; i++)
     {
      string err = "";
      int closed = g_exec.ClosePositions(symbols[i], InpMagicNumber, -1, err);
      if(closed > 0)
         g_log.Trade("CLOSE", StringFormat("reason=%s symbol=%s closed=%d", reason, symbols[i], closed));
      if(g_exec.HasPosition(symbols[i], InpMagicNumber, -1))
         g_log.Error("RISK", StringFormat("flatten incomplete symbol=%s reason=%s err=%s", symbols[i], reason, err));
     }
  }

//+------------------------------------------------------------------+
//| SuperTrend reversal / optional EMA-trend exits (own magic only). |
//+------------------------------------------------------------------+
void ManageExits(const STResult &st, const EmaTrendState &ema)
  {
   if(st.valid && StExitEnabled())
     {
      if(st.dir == SMCTREND_DIR_SELL)
         CloseOwnDirection(POSITION_TYPE_BUY, "SuperTrend bearish");
      if(st.dir == SMCTREND_DIR_BUY)
         CloseOwnDirection(POSITION_TYPE_SELL, "SuperTrend bullish");
     }
   if(InpExitOnEmaCross && ema.valid)
     {
      if(ema.bearish)
         CloseOwnDirection(POSITION_TYPE_BUY, "EMA trend bearish");
      if(ema.bullish)
         CloseOwnDirection(POSITION_TYPE_SELL, "EMA trend bullish");
     }
  }

//+------------------------------------------------------------------+
//| Realize R multiples of closed EA positions and refresh statistics.|
//+------------------------------------------------------------------+
void SyncExpectancy()
  {
   if(!g_sizer.Enabled())
      return;
   double closedRs[], closedNets[], closedRisks[];
   ulong closedIds[];
   string syncErr = "";
   int closed = g_sizer.Sync(closedRs, closedNets, closedRisks, closedIds, syncErr);
   for(int i = 0; i < closed; i++)
      g_log.Trade("EXPECTANCY", StringFormat("realized id=%s net=%.2f risk=%.2f R=%.4f | n=%d E=%.4fR",
                                             IntegerToString((long)closedIds[i]), closedNets[i],
                                             closedRisks[i], closedRs[i],
                                             g_sizer.Count(), g_sizer.ExpectancyR()));
   if(closed > 0)
     {
      string gate = "";
      bool allowed = g_sizer.EntryAllowed(gate);
      g_log.Info("EXPECTANCY", StringFormat("state n=%d/%d sumR=%.4f E=%.4fR | mode=%s | entries=%s | multiplier=%.4f",
                                            g_sizer.Count(), g_sizer.MinSamples(),
                                            g_sizer.SumR(), g_sizer.ExpectancyR(),
                                            g_sizer.ModeName(),
                                            (allowed ? "allowed" : "blocked"),
                                            g_sizer.RiskMultiplier()));
      if(!allowed)
         g_log.Info("EXPECTANCY", StringFormat("new entries blocked: %s", gate));
      else if(g_sizer.IsProbe())
         g_log.Info("EXPECTANCY", StringFormat("probe mode: entries limited to one reduced-size position (probePct=%.2f%%)",
                                               InpExpectancyProbeRiskPct));
     }
   if(syncErr != "")
      g_log.Warn("EXPECTANCY", syncErr);
  }

//+------------------------------------------------------------------+
//| Try to open one entry in the given direction.                    |
//+------------------------------------------------------------------+
void TryEnter(const int direction, const bool allowed, const bool trigger, const double atr,
              const bool dailyBlocked)
  {
   if(!trigger)
      return;

   string sdir = (direction == SMCTREND_DIR_BUY ? "BUY" : "SELL");
   if(!allowed)
     {
      g_log.Info("ENTRY", StringFormat("SKIP %s: direction disabled by input", sdir));
      return;
     }
   if(dailyBlocked)
     {
      g_log.Info("ENTRY", StringFormat("SKIP %s: daily loss guard active", sdir));
      return;
     }
   string gateReason = "";
   if(!g_sizer.EntryAllowed(gateReason))
     {
      g_log.Info("ENTRY", StringFormat("SKIP %s: %s", sdir, gateReason));
      return;
     }
   bool probeMode = (InpUseExpectancySizing && g_sizer.IsProbe());
   if(InpCooldownSeconds > 0 && g_lastEntryServerTime > 0 &&
      (TimeCurrent() - g_lastEntryServerTime) < InpCooldownSeconds)
     {
      g_log.Info("ENTRY", StringFormat("SKIP %s: cooldown %ds not elapsed", sdir, InpCooldownSeconds));
      return;
     }

   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick))
     {
      g_log.Error("ENTRY", StringFormat("SKIP %s: SymbolInfoTick failed err=%d", sdir, GetLastError()));
      return;
     }
   double spreadRaw = (tick.ask - tick.bid) / _Point;
   int spreadPoints = (int)MathRound(spreadRaw);
   if(InpUseSpreadFilter && InpMaxSpreadPoints > 0 && spreadPoints > InpMaxSpreadPoints)
     {
      g_log.Info("ENTRY", StringFormat("SKIP %s: spread %d points > max %d", sdir, spreadPoints, InpMaxSpreadPoints));
      return;
     }

   int oppositeType = (direction == SMCTREND_DIR_BUY) ? (int)POSITION_TYPE_SELL : (int)POSITION_TYPE_BUY;

   //--- Defensive: a failed exit must not allow opening an opposite position.
   if(g_exec.HasPosition(_Symbol, InpMagicNumber, oppositeType))
     {
      string cerr = "";
      g_exec.ClosePositions(_Symbol, InpMagicNumber, oppositeType, cerr);
      if(g_exec.HasPosition(_Symbol, InpMagicNumber, oppositeType))
        {
         g_log.Error("ENTRY", StringFormat("SKIP %s: opposite position still open after close attempt err=%s", sdir, cerr));
         return;
        }
      g_log.Trade("CLOSE", StringFormat("closed residual opposite position before %s entry", sdir));
     }

   //--- Position count cap (own magic, this symbol only).
   int ownCount = g_exec.CountPositions(_Symbol, InpMagicNumber, -1);
   if(probeMode && ownCount >= 1)
     {
      g_log.Info("ENTRY", StringFormat("SKIP %s: probe mode allows one position only (%d open)", sdir, ownCount));
      return;
     }
   if(ownCount >= InpMaxPositionsPerSymbol)
     {
      g_log.Info("ENTRY", StringFormat("SKIP %s: max positions per symbol reached (%d/%d)",
                                       sdir, ownCount, InpMaxPositionsPerSymbol));
      return;
     }
   if(!g_isHedging)
     {
      //--- Netting accounts keep one net position per symbol: no add-ons.
      if(ownCount >= 1)
        {
         g_log.Info("ENTRY", StringFormat("SKIP %s: netting account allows a single net position only", sdir));
         return;
        }
     }

   //--- Total volume cap across all symbols owned by this magic.
   double totalLots = g_exec.SumVolumeAll(InpMagicNumber, -1);
   double remainingCap = -1.0;
   if(InpMaxTotalLots > 0.0)
     {
      remainingCap = InpMaxTotalLots - totalLots;
      if(remainingCap < 0.0)
         remainingCap = 0.0;
      if(remainingCap <= 0.0)
        {
         g_log.Info("ENTRY", StringFormat("SKIP %s: total volume cap reached (%.2f/%.2f lots)",
                                          sdir, totalLots, InpMaxTotalLots));
         return;
        }
     }

   double entryPrice = (direction == SMCTREND_DIR_BUY) ? tick.ask : tick.bid;

   //--- Stops and targets.
   ProtectionSpec prot;
   prot = MakeProtectionSpec();
   double sl = 0.0, tp = 0.0, slDist = 0.0, tpDist = 0.0;
   string reason = "";
   if(!CRiskManager::ComputeStops(_Symbol, direction, entryPrice, atr, prot, sl, tp, slDist, tpDist, reason))
     {
      g_log.Warn("ENTRY", StringFormat("SKIP %s: stops rejected: %s", sdir, reason));
      return;
     }

   //--- Volume sizing.
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   double freeMargin = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
   SizingSpec sizing;
   sizing = MakeSizingSpec();
   double appliedRiskPct = 0.0;
   if(probeMode)
     {
      // E<=0 after enough closed trades: no normal entry, only a small probe
      // position so the realised-R sample can keep growing and recover.
      double probePct = InpExpectancyProbeRiskPct;
      if(InpRiskMode == RISK_MODE_PERCENT_EQUITY && InpRiskPercent < probePct)
         probePct = InpRiskPercent;
      if(!MathIsValidNumber(probePct) || probePct <= 0.0)
        {
         g_log.Info("ENTRY", StringFormat("SKIP %s: effective probe risk %.6f%% is not positive", sdir, probePct));
         return;
        }
      if(probePct > 100.0)
         probePct = 100.0;
      appliedRiskPct = probePct;
      sizing.riskMode = RISK_MODE_PERCENT_EQUITY;
      sizing.riskPercent = appliedRiskPct;
      // Probe risk budget can be below one broker volume step; allow the minimum lot
      // (still subject to total-volume and 35% margin caps) so probes are not blocked.
      sizing.allowMinLotOverRisk = true;
     }
   else if(InpUseExpectancySizing && InpRiskMode == RISK_MODE_PERCENT_EQUITY)
     {
      double multiplier = g_sizer.RiskMultiplier();
      appliedRiskPct = InpRiskPercent * multiplier;
      if(!MathIsValidNumber(appliedRiskPct) || appliedRiskPct <= 0.0)
        {
         g_log.Info("ENTRY", StringFormat("SKIP %s: effective expectancy risk %.6f%% is not positive", sdir, appliedRiskPct));
         return;
        }
      // Safety clamp; in practice the margin cap below is the binding constraint.
      if(appliedRiskPct > 100.0)
         appliedRiskPct = 100.0;
      sizing.riskPercent = appliedRiskPct;
      // Once E[R] is active, a small positive E can produce a risk budget below one
      // broker step. Use the minimum lot (within volume/margin caps) instead of
      // stalling forever at below_min_lot with E frozen.
      if(g_sizer.Count() >= g_sizer.MinSamples())
         sizing.allowMinLotOverRisk = true;
     }
   if(InpMaxMarginUsagePct > 0.0)
     {
      string marginErr = "";
      double ownMargin = g_exec.SumMarginAll(InpMagicNumber, marginErr);
      if(ownMargin < 0.0)
        {
         g_log.Warn("ENTRY", StringFormat("SKIP %s: cannot compute EA margin usage: %s", sdir, marginErr));
         return;
        }
      sizing.ownMarginUsed = ownMargin;
     }
   double lots = 0.0, riskMoney = 0.0;
   if(!CRiskManager::ComputeLots(_Symbol, direction, entryPrice, slDist, equity, freeMargin, remainingCap,
                                 sizing, lots, riskMoney, reason))
     {
      g_log.Warn("ENTRY", StringFormat("SKIP %s: lot sizing rejected: %s", sdir, reason));
      return;
     }

   //--- Live spread re-check right before sending (price may have moved above).
   MqlTick tick2;
   if(!SymbolInfoTick(_Symbol, tick2))
     {
      g_log.Error("ENTRY", StringFormat("SKIP %s: SymbolInfoTick(before send) failed err=%d", sdir, GetLastError()));
      return;
     }
   int spreadNow = (int)MathRound((tick2.ask - tick2.bid) / _Point);
   if(InpUseSpreadFilter && InpMaxSpreadPoints > 0 && spreadNow > InpMaxSpreadPoints)
     {
      g_log.Info("ENTRY", StringFormat("SKIP %s: spread %d points > max %d before send", sdir, spreadNow, InpMaxSpreadPoints));
      return;
     }

   string error = "";
   ulong ticket = 0;
   if(!g_exec.OpenMarket(_Symbol, direction, lots, slDist, tpDist, error, ticket))
     {
      g_log.Error("ENTRY", StringFormat("FAILED %s lots=%.2f slDist=%.5f tpDist=%.5f spread=%d err=%s",
                                        sdir, lots, slDist, tpDist, spreadNow, error));
      return;
     }

   g_lastEntryServerTime = TimeCurrent();
   g_log.Trade("OPEN", StringFormat("dir=%s lots=%.2f risk=%.2f sl=%.5f tp=%.5f slDist=%.5f tpDist=%.5f spread=%d ticket=%s",
                                    sdir, lots, riskMoney, sl, tp, slDist, tpDist, spreadNow,
                                    IntegerToString((long)ticket)));
   if(InpUseExpectancySizing)
     {
      string trackErr = "";
      bool tracked = g_sizer.RegisterNewPosition(riskMoney, trackErr);
      if(!tracked)
         g_log.Warn("EXPECTANCY", StringFormat("position ticket=%s opened but not tracked: %s",
                                               IntegerToString((long)ticket), trackErr));
      else if(trackErr != "")
         g_log.Warn("EXPECTANCY", trackErr);
     }
   double actualRiskPct = (equity > 0.0 ? riskMoney / equity * 100.0 : 0.0);
   g_log.Info("RISK", StringFormat("entry %s lots=%.2f riskMoney=%.2f actualRiskPct=%.3f%% targetRiskPct=%.3f%% | mode=%s E=%.4fR n=%d/%d | ownMargin=%.2f cap=%.1f%% equity=%.2f",
                                   sdir, lots, riskMoney, actualRiskPct, appliedRiskPct,
                                   g_sizer.ModeName(), g_sizer.ExpectancyR(), g_sizer.Count(), g_sizer.MinSamples(),
                                   sizing.ownMarginUsed, InpMaxMarginUsagePct, equity));
  }

//+------------------------------------------------------------------+
//| Evaluate one newly closed bar. Never called for the forming bar. |
//+------------------------------------------------------------------+
void EvaluateClosedBar(const datetime closedTime, const bool dailyBlocked)
  {
   int avail = Bars(_Symbol, _Period);
   int copyCount = InpSignalHistoryBars;
   if(copyCount > avail - 1)
      copyCount = avail - 1;
   int minRequired = MinimumSignalBars();
   if(copyCount < minRequired)
     {
      g_log.Warn("DATA", StringFormat("closed bars available=%d < required=%d; skip bar %s",
                                      copyCount, minRequired, TimeToString(closedTime, TIME_DATE | TIME_MINUTES)));
      return;
     }

   MqlRates rates[];
   ArraySetAsSeries(rates, false);
   int got = CopyRates(_Symbol, _Period, 1, copyCount, rates);
   if(got < minRequired)
     {
      g_log.Warn("DATA", StringFormat("CopyRates got=%d required=%d err=%d; skip bar %s",
                                      got, minRequired, GetLastError(), TimeToString(closedTime, TIME_DATE | TIME_MINUTES)));
      return;
     }

   //--- Core SuperTrend (computed from closed bars only).
   STResult st;
   if(!CSuperTrend::GetLatest(rates, InpStAtrPeriod, InpStMultiplier, InpStPriceSource, st) || !st.valid)
     {
      g_log.Warn("SIGNAL", StringFormat("SuperTrend result invalid on bar %s; skip bar",
                                         TimeToString(closedTime, TIME_DATE | TIME_MINUTES)));
      return;
     }

   //--- Chart EMA trend.
   EmaTrendState ema;
   if(!g_emaChart.Read(ema, InpRequireBothSlopes))
      g_log.Warn("DATA", "Chart EMA not ready or invalid; no new entries this bar (exits still processed)");
   bool emaLong  = (ema.valid && ema.bullish);
   bool emaShort = (ema.valid && ema.bearish);

   //--- Higher-timeframe EMA filter (optional).
   EmaTrendState htf;
   bool htfLong = true, htfShort = true;
   if(InpHtfMode != HTF_FILTER_OFF)
     {
      if(g_emaHtf.Read(htf, true) && htf.valid)
        {
         htfLong  = htf.bullish;
         htfShort = htf.bearish;
        }
      else
        {
         htfLong = false;
         htfShort = false;
         g_log.Warn("DATA", StringFormat("HTF EMA (%s) not ready; no new entries this bar", EnumToString(InpHtfTimeframe)));
        }
     }

   //--- Native SMC confluence filter (optional; never reads SMC Analytics objects).
   SmcState smc;
   ZeroMemory(smc);
   bool smcUsable = true;
   if(InpSmcMode != SMC_MODE_OFF)
     {
      double stAtr[], stLine[];
      int stDir[];
      if(!CSuperTrend::Calculate(rates, InpStAtrPeriod, InpStMultiplier, InpStPriceSource, stAtr, stLine, stDir))
        {
         smcUsable = false;
        }
      else
        {
         SmcConfig scfg;
         scfg = MakeSmcConfig();
         smcUsable = CSmcFilter::Evaluate(rates, stAtr, scfg, smc);
         if(!smcUsable || !smc.valid)
           {
            smcUsable = false;
            smc.valid = false;
            smc.longAllowed = false;
            smc.shortAllowed = false;
           }
        }
      if(!smcUsable)
         g_log.Warn("SMC", "SMC filter could not be evaluated; no new entries this bar");
     }
   bool smcLong = true, smcShort = true;
   if(InpSmcMode != SMC_MODE_OFF)
     {
      smcLong  = (smcUsable && smc.valid && smc.longAllowed);
      smcShort = (smcUsable && smc.valid && smc.shortAllowed);
     }

   //--- Pure signal evaluation.
   SignalInputs si;
   si.st = st;
   si.ablation = InpAblationMode;
   si.emaValid = ema.valid;
   si.emaBullish = emaLong;
   si.emaBearish = emaShort;
   si.emaFastNow = ema.fastNow;
   si.emaFastPrev = ema.fastPrev;
   si.emaSlowNow = ema.slowNow;
   si.emaSlowPrev = ema.slowPrev;
   si.htfLongOK  = htfLong;
   si.htfShortOK = htfShort;
   si.smcLongOK  = smcLong;
   si.smcShortOK = smcShort;

   SignalEvaluation ev;
   CSignalEngine::Evaluate(si, InpEntryMode, g_firstEvalDone, g_prevRawLong, g_prevRawShort, ev);

   //--- Human-readable context (>= info: always unless InpQuietBarLog; full detail: verbose).
   if(!InpQuietBarLog)
     {
      if(InpVerboseLog)
        {
         g_log.Info("SIGNAL", StringFormat("bar=%s arm=%s ST=%s(prev=%s,flipUp=%s,flipDown=%s,line=%.5f,atr=%.5f) EMA=%s(f=%.5f/%.5f,s=%.5f/%.5f) HTF=%s SMC=%s(bias=%d,valid=%s) rawL=%s rawS=%s trigL=%s trigS=%s",
                                           TimeToString(closedTime, TIME_DATE | TIME_MINUTES),
                                           EnumToString(InpAblationMode),
                                           DirText(st.dir), DirText(st.prevDir),
                                           (st.flipUp ? "1" : "0"), (st.flipDown ? "1" : "0"),
                                           st.line, st.atr,
                                           EmaText(ema), ema.fastNow, ema.fastPrev, ema.slowNow, ema.slowPrev,
                                           (InpHtfMode == HTF_FILTER_OFF ? "off" : (htf.valid ? (htf.bullish ? "bull" : (htf.bearish ? "bear" : "transition")) : "not-ready")),
                                           SmcText(smc, smcUsable), smc.bias, (smc.valid ? "1" : "0"),
                                           (ev.rawLong ? "1" : "0"), (ev.rawShort ? "1" : "0"),
                                           (ev.longTrigger ? "1" : "0"), (ev.shortTrigger ? "1" : "0")));
        }
      else
        {
         g_log.Info("SIGNAL", StringFormat("bar=%s arm=%s ST=%s EMA=%s rawL=%s rawS=%s trigL=%s trigS=%s",
                                           TimeToString(closedTime, TIME_DATE | TIME_MINUTES),
                                           EnumToString(InpAblationMode),
                                           DirText(st.dir), EmaText(ema),
                                           (ev.rawLong ? "1" : "0"), (ev.rawShort ? "1" : "0"),
                                           (ev.longTrigger ? "1" : "0"), (ev.shortTrigger ? "1" : "0")));
        }

      if(ev.firstObservation)
        {
         g_log.Info("SIGNAL", "First closed-bar observation after attach: state initialised, no entry on this bar");
        }
      else if(IsStTriggerArm())
        {
         if(st.flipUp && !ev.longTrigger)
            g_log.Info("SIGNAL", StringFormat("SuperTrend flip UP not traded: %s",
                                              (ev.longBlockReason == "" ? "long disabled by input" : ev.longBlockReason)));
         if(st.flipDown && !ev.shortTrigger)
            g_log.Info("SIGNAL", StringFormat("SuperTrend flip DOWN not traded: %s",
                                              (ev.shortBlockReason == "" ? "short disabled by input" : ev.shortBlockReason)));
        }
     }

   //--- 1) Exits first: reverse SuperTrend (and optional EMA trend) closes own opposite positions.
   ManageExits(st, ema);
   //--- Realize just-closed positions before any reversal entry on this bar.
   SyncExpectancy();

   //--- 2) Entries: only on this newly closed bar's trigger.
   if(!ev.firstObservation)
     {
      TryEnter(SMCTREND_DIR_BUY, InpAllowBuy, ev.longTrigger, st.atr, dailyBlocked);
      TryEnter(SMCTREND_DIR_SELL, InpAllowSell, ev.shortTrigger, st.atr, dailyBlocked);
     }

   //--- 3) Remember raw states for the next closed bar's edge detection.
   g_prevRawLong = ev.rawLong;
   g_prevRawShort = ev.rawShort;
   g_firstEvalDone = true;
  }

//+------------------------------------------------------------------+
//| Expert initialization                                             |
//+------------------------------------------------------------------+
int OnInit()
  {
   string reason = "";
   if(!ValidateInputs(reason))
     {
      PrintFormat("SMC Trend EA: invalid inputs: %s", reason);
      return INIT_PARAMETERS_INCORRECT;
     }

   long login = AccountInfoInteger(ACCOUNT_LOGIN);
   g_log.Init(login, _Symbol, _Period, InpEnableJournal);

   //--- Reset runtime state (OnInit may run again after recompile/reload).
   g_firstEvalDone = false;
   g_prevRawLong = false;
   g_prevRawShort = false;
   g_observerLogged = false;
   g_dailyBlockedPrev = false;
   g_lastClosedBar = 0;
   g_lastEntryServerTime = 0;
   g_sizer.Reset();

   //--- Chart EMA handles.
   if(!g_emaChart.Init(_Symbol, _Period, InpEmaFastPeriod, InpEmaSlowPeriod))
     {
      g_log.Error("INIT", StringFormat("Failed to create chart EMA handles (%d/%d) err=%d",
                                       InpEmaFastPeriod, InpEmaSlowPeriod, GetLastError()));
      return INIT_FAILED;
     }

   //--- HTF EMA handles.
   if(InpHtfMode != HTF_FILTER_OFF)
     {
      if(!g_emaHtf.Init(_Symbol, InpHtfTimeframe, InpHtfFastPeriod, InpHtfSlowPeriod))
        {
         g_log.Error("INIT", StringFormat("Failed to create HTF EMA handles (%s %d/%d) err=%d",
                                          EnumToString(InpHtfTimeframe), InpHtfFastPeriod, InpHtfSlowPeriod, GetLastError()));
         g_emaChart.Deinit();
         return INIT_FAILED;
        }
     }

   //--- Trade executor.
   if(!g_exec.Init(_Symbol, InpMagicNumber, InpSlippagePoints, InpMaxRetries))
     {
      g_log.Error("INIT", "Trade executor initialization failed");
      g_emaChart.Deinit();
      g_emaHtf.Deinit();
      return INIT_FAILED;
     }

   //--- Expectancy-adaptive sizing state (file persistence in live only).
   if(InpUseExpectancySizing)
     {
      bool tester = (MQLInfoInteger(MQL_TESTER) != 0 || MQLInfoInteger(MQL_OPTIMIZATION) != 0);
      string sizerErr = "";
      if(!g_sizer.Init(_Symbol, InpMagicNumber, login, true, tester, InpExpectancyMinSamples, sizerErr))
        {
         g_log.Error("INIT", StringFormat("Expectancy sizer initialization failed: %s", sizerErr));
         g_emaChart.Deinit();
         g_emaHtf.Deinit();
         return INIT_FAILED;
        }
      string adoptErr = "";
      int adopted = g_sizer.AdoptExistingPositions(adoptErr);
      if(adopted > 0)
         g_log.Trade("EXPECTANCY", StringFormat("adopted %d existing position(s)", adopted));
      if(adoptErr != "")
         g_log.Warn("EXPECTANCY", adoptErr);
      string gate = "";
      bool allowed = g_sizer.EntryAllowed(gate);
      g_log.Info("EXPECTANCY", StringFormat("initialized n=%d/%d E=%.4fR mode=%s entries=%s multiplier=%.4f probePct=%.2f%% file=%s",
                                            g_sizer.Count(), g_sizer.MinSamples(),
                                            g_sizer.ExpectancyR(), g_sizer.ModeName(),
                                            (allowed ? "allowed" : "blocked"),
                                            g_sizer.RiskMultiplier(),
                                            InpExpectancyProbeRiskPct,
                                            (tester ? "(tester: in-memory only)" : g_sizer.FilePath())));
      if(!allowed)
         g_log.Info("EXPECTANCY", StringFormat("new entries blocked: %s", gate));
     }

   //--- Daily loss guard.
   if(!g_daily.Init(login))
      g_log.Warn("INIT", "Daily loss guard Init returned false; guard may be unavailable");

   //--- Chart ownership lock.
   if(!g_lock.Init(_Symbol, login, InpLockTimeoutSeconds, InpEnableChartLock))
      g_log.Warn("INIT", StringFormat("Chart lock Init returned false (name=%s); this instance will observe ownership",
                                      g_lock.Name()));

   //--- Account mode.
   ENUM_ACCOUNT_MARGIN_MODE mmode = (ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE);
   g_isHedging = (mmode == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING);
   if(!g_isHedging && InpMaxPositionsPerSymbol > 1)
      g_log.Warn("INIT", StringFormat("Netting account detected: add-on entries disabled (max positions input %d degrades to 1)",
                                      InpMaxPositionsPerSymbol));

   //--- Heartbeat timer for the chart lock (live only).
   if(InpEnableChartLock && !MQLInfoInteger(MQL_TESTER))
     {
      if(!EventSetTimer(1))
         g_log.Warn("INIT", StringFormat("EventSetTimer(1) failed err=%d; lock renewed on ticks only", GetLastError()));
     }

   g_log.Info("INIT", StringFormat("SMC Trend EA v1.12 on %s %s | magic=%s | ST(%d,%.2f,%s) | EMA(%d,%d,bothSlopes=%s) | entry=%s | buy=%s sell=%s | EMAcrossExit=%s | HTF=%s | SMC=%s | spreadFilter=%s max=%d | risk=%s pct=%.2f fixed=%.2f maxLots=%.2f maxPos=%d | expSizing=%s minSamples=%d probePct=%.2f%% maxMargin=%.1f%% | SL=%s %.2f/%.2f | TP=%s %.2f/%.3f/%.2f | dailyLoss=%s %.2f%% close=%s | hedge=%s | lock=%s(%ds) | ablation=%s quietBarLog=%s",
                                    _Symbol, EnumToString(_Period), IntegerToString(InpMagicNumber),
                                    InpStAtrPeriod, InpStMultiplier, EnumToString(InpStPriceSource),
                                    InpEmaFastPeriod, InpEmaSlowPeriod, OnOff(InpRequireBothSlopes),
                                    EnumToString(InpEntryMode), OnOff(InpAllowBuy), OnOff(InpAllowSell),
                                    OnOff(InpExitOnEmaCross),
                                    (InpHtfMode == HTF_FILTER_OFF ? "off" : EnumToString(InpHtfTimeframe)),
                                    EnumToString(InpSmcMode),
                                    OnOff(InpUseSpreadFilter), InpMaxSpreadPoints,
                                    EnumToString(InpRiskMode), InpRiskPercent, InpFixedLots, InpMaxTotalLots, InpMaxPositionsPerSymbol,
                                    OnOff(InpUseExpectancySizing), InpExpectancyMinSamples, InpExpectancyProbeRiskPct, InpMaxMarginUsagePct,
                                    EnumToString(InpSlMode), InpSlAtrMultiplier, InpSlFixedPoints,
                                    EnumToString(InpTpMode), InpTpRiskReward, InpTpAtrMultiplier, InpTpFixedPoints,
                                    OnOff(InpUseDailyLossLimit), InpDailyLossLimitPct, OnOff(InpCloseOnDailyLoss),
                                    (g_isHedging ? "hedging" : "netting"),
                                    OnOff(InpEnableChartLock), InpLockTimeoutSeconds,
                                    EnumToString(InpAblationMode), OnOff(InpQuietBarLog)));

   g_log.Info("INIT", StringFormat("Account=%s leverage=1:%d balance=%.2f equity=%.2f currency=%s",
                                    IntegerToString(login),
                                    (int)AccountInfoInteger(ACCOUNT_LEVERAGE),
                                    AccountInfoDouble(ACCOUNT_BALANCE),
                                    AccountInfoDouble(ACCOUNT_EQUITY),
                                    AccountInfoString(ACCOUNT_CURRENCY)));
   return INIT_SUCCEEDED;
  }

//+------------------------------------------------------------------+
//| Expert deinitialization                                           |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   g_lock.Release();
   g_log.Info("DEINIT", StringFormat("EA removed/stopped reason=%d", reason));
   g_log.Deinit();
   g_emaChart.Deinit();
   g_emaHtf.Deinit();
  }

//+------------------------------------------------------------------+
//| Heartbeat timer keeps the per-symbol lock alive between ticks.   |
//+------------------------------------------------------------------+
void OnTimer()
  {
   if(MQLInfoInteger(MQL_TESTER))
      return;
   g_lock.Heartbeat();
  }

//+------------------------------------------------------------------+
//| Expert tick handler                                              |
//+------------------------------------------------------------------+
void OnTick()
  {
   //--- 1) Chart ownership: only one instance trades per account+symbol.
   if(!g_lock.IsOwner())
     {
      if(!g_observerLogged)
        {
         g_log.Warn("LOCK", StringFormat("Another chart instance owns %s; this chart observes only", g_lock.Name()));
         g_observerLogged = true;
        }
      return;
     }
   if(g_observerLogged)
     {
      g_log.Info("LOCK", StringFormat("This chart instance is now the lock owner of %s", g_lock.Name()));
      g_observerLogged = false;
     }
   //--- Realize any positions closed since the previous tick (SL/TP/manual).
   SyncExpectancy();

   //--- 2) Daily loss guard: evaluated every tick, account-wide via shared GV.
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   bool justBreached = false;
   bool dailyBlocked = g_daily.Update(equity, TimeCurrent(), InpDailyLossLimitPct,
                                     InpUseDailyLossLimit, justBreached);
   if(dailyBlocked && !g_dailyBlockedPrev)
      g_log.Warn("RISK", StringFormat("Daily loss guard ACTIVE: equity=%.2f baseline=%.2f drawdown=%.2f%% limit=%.2f%%",
                                     equity, g_daily.BaselineEquity(), g_daily.CurrentDrawdownPct(equity), InpDailyLossLimitPct));
   if(!dailyBlocked && g_dailyBlockedPrev)
      g_log.Info("RISK", StringFormat("Daily loss guard reset: equity=%.2f baseline=%.2f", equity, g_daily.BaselineEquity()));
   g_dailyBlockedPrev = dailyBlocked;

   if(justBreached)
     {
      g_log.Warn("RISK", StringFormat("Daily loss limit breached just now (equity=%.2f baseline=%.2f); closeOnDailyLoss=%s",
                                     equity, g_daily.BaselineEquity(), OnOff(InpCloseOnDailyLoss)));
      if(InpCloseOnDailyLoss)
         CloseAllOwnPositions("daily loss limit breached");
     }

   //--- 3) Closed-bar gate: evaluate exactly once per newly closed bar.
   datetime closedTime = iTime(_Symbol, _Period, 1);
   if(closedTime <= 0)
      return;
   if(closedTime == g_lastClosedBar)
      return;
   g_lastClosedBar = closedTime;

   //--- 4) Evaluate signal, manage exits, open new entries.
   EvaluateClosedBar(closedTime, dailyBlocked);
  }

//+------------------------------------------------------------------+
