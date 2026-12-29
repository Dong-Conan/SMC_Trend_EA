//+------------------------------------------------------------------+
//| Inputs.mqh                                                       |
//| All user inputs for SMC Trend EA (included only by the main EA)  |
//+------------------------------------------------------------------+
#ifndef SMCTREND_INPUTS_MQH
#define SMCTREND_INPUTS_MQH

input group "=== 01 Core: SuperTrend ==="
input int                 InpStAtrPeriod        = 10;              // SuperTrend ATR period
input double              InpStMultiplier       = 3.0;             // SuperTrend ATR multiplier
input ENUM_ST_SOURCE      InpStPriceSource      = ST_SOURCE_HL2;    // SuperTrend price source
input int                 InpSignalHistoryBars   = 1000;            // Closed bars used to recompute SuperTrend

input group "=== 02 Core: EMA Trend ==="
input int                 InpEmaFastPeriod      = 20;              // Short EMA period (chart TF)
input int                 InpEmaSlowPeriod      = 50;              // Long EMA period (chart TF)
input bool                InpRequireBothSlopes  = true;            // Require both EMAs rising/falling

input group "=== 03 Entry and Exits ==="
input bool                InpAllowBuy           = true;            // Allow new BUY entries
input bool                InpAllowSell          = true;            // Allow new SELL entries
input ENUM_ENTRY_MODE     InpEntryMode          = ENTRY_FLIP_ONLY;  // Entry trigger mode
input bool                InpExitOnEmaCross     = false;           // Optional: also close own positions on opposite EMA trend
input int                 InpCooldownSeconds    = 0;               // Minimum seconds between new entries (0 = off)

input group "=== 03b Research Ablation (diagnostic only; default = v1.11) ==="
input ENUM_ABLATION_MODE  InpAblationMode       = ABLATION_BASELINE; // P2.5 arm: 0=A..5=F (0 = v1.11 baseline)

input group "=== 04 Optional Filters ==="
input ENUM_HTF_FILTER_MODE InpHtfMode           = HTF_FILTER_OFF;  // Higher-timeframe EMA filter
input ENUM_TIMEFRAMES      InpHtfTimeframe       = PERIOD_H1;       // Higher timeframe (must exceed chart TF)
input int                 InpHtfFastPeriod      = 50;              // HTF fast EMA period
input int                 InpHtfSlowPeriod      = 200;             // HTF slow EMA period
input bool                InpUseSpreadFilter    = true;            // Enable spread filter
input int                 InpMaxSpreadPoints    = 20;              // Maximum allowed spread in points

input group "=== 05 SMC Filter (EA-native, optional) ==="
input ENUM_SMC_MODE       InpSmcMode            = SMC_MODE_OFF;    // SMC mode (off/basic/strict)
input int                 InpSmcSwingLookback   = 5;               // Swing pivot strength (major structure)
input int                 InpSmcInternalLookback= 2;               // Internal pivot strength (trigger)
input int                 InpSmcRangeLookback   = 50;              // Bars in premium/discount range
input int                 InpSmcZoneLookback    = 100;             // Bars searched for OB/FVG zones
input int                 InpSmcRetestBars      = 5;               // Recent bars for zone retest
input int                 InpSmcTriggerBars     = 5;               // Recent bars for internal break
input double              InpSmcDisplacementAtr = 1.0;             // OB displacement in ATR multiples

input group "=== 06 Risk and Position Limits ==="
input ENUM_RISK_MODE      InpRiskMode           = RISK_MODE_PERCENT_EQUITY; // Lot sizing mode
input double              InpRiskPercent        = 0.5;             // Base risk per entry (% of equity; scaled by expectancy)
input bool                InpUseExpectancySizing = true;           // Adaptive risk: after min samples, scale by E[R] or probe when E<=0
input int                 InpExpectancyMinSamples = 15;            // Closed trades before E[R] may gate or scale risk
input double              InpExpectancyProbeRiskPct = 0.10;        // Probe risk (% of equity) when E<=0 after min samples
input double              InpMaxMarginUsagePct  = 35.0;            // Max EA margin use (% of equity; 0 = off)
input double              InpFixedLots          = 0.10;            // Fixed lots (used when risk mode = fixed)
input double              InpMaxTotalLots        = 0.0;             // Max total lots owned by this EA (0 = unlimited)
input int                 InpMaxPositionsPerSymbol = 3;            // Max own positions per symbol
input bool                InpUseDailyLossLimit  = true;            // Enable daily loss guard
input double              InpDailyLossLimitPct  = 15.0;            // Daily loss limit (% of day-start equity)
input bool                InpCloseOnDailyLoss   = false;           // Close own positions when daily loss limit is breached

input group "=== 07 Stop Loss and Take Profit ==="
input ENUM_SL_MODE        InpSlMode             = SL_MODE_FIXED_POINTS; // Stop-loss mode
input double              InpSlAtrMultiplier    = 1.5;             // SL ATR multiplier
input int                 InpSlFixedPoints      = 150;             // SL fixed points
input ENUM_TP_MODE        InpTpMode             = TP_MODE_RR_RATIO; // Take-profit mode
input double              InpTpRiskReward       = 2.0;             // TP Risk:Reward ratio
input double              InpTpAtrMultiplier    = 3.0;             // TP ATR multiplier
input int                 InpTpFixedPoints      = 300;             // TP fixed points

input group "=== 08 Execution and Protection ==="
input long                InpMagicNumber        = 20261228;        // Magic number (EA ownership)
input int                 InpSlippagePoints     = 20;              // Max slippage/deviation (points)
input int                 InpMaxRetries         = 3;               // Max execution retries
input bool                InpEnableChartLock    = true;            // Prevent duplicate trading from multiple charts (per symbol)
input int                 InpLockTimeoutSeconds = 15;              // Lock heartbeat timeout (seconds)

input group "=== 09 Logging ==="
input bool                InpEnableJournal      = true;            // Write CSV journal to Common\Files\SMCTrend
input bool                InpVerboseLog         = false;           // Verbose signal diagnostics
input bool                InpQuietBarLog        = false;           // Suppress per-bar SIGNAL logs (research only; no trading effect)

#endif // SMCTREND_INPUTS_MQH
