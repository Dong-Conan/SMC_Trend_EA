//+------------------------------------------------------------------+
//| Types.mqh                                                        |
//| Shared enums and POD structures for SMC Trend EA                 |
//+------------------------------------------------------------------+
#ifndef SMCTREND_TYPES_MQH
#define SMCTREND_TYPES_MQH

//--- Trade direction constants (also used for position type filter helpers)
#define SMCTREND_DIR_BUY   1
#define SMCTREND_DIR_SELL  -1
#define SMCTREND_DIR_NONE  0

//--- SuperTrend price source
enum ENUM_ST_SOURCE
  {
   ST_SOURCE_HL2   = 0,   // Median price (H+L)/2
   ST_SOURCE_CLOSE = 1    // Close price
  };

//--- Optional higher-timeframe EMA filter
enum ENUM_HTF_FILTER_MODE
  {
   HTF_FILTER_OFF       = 0,  // Off
   HTF_FILTER_EMA_TREND = 1   // HTF EMA fast/slow trend
  };

//--- EA-native SMC confluence filter (Route A)
enum ENUM_SMC_MODE
  {
   SMC_MODE_OFF    = 0,  // Off
   SMC_MODE_BASIC  = 1,  // Basic: swing bias + premium/discount
   SMC_MODE_STRICT = 2   // Strict: basic + zone retest + internal break trigger
  };

//--- Entry trigger mode
enum ENUM_ENTRY_MODE
  {
   ENTRY_FLIP_ONLY  = 0,  // Only on SuperTrend flip
   ENTRY_SETUP_EDGE = 1   // On SuperTrend flip or full-setup re-alignment (allows add-ons up to cap)
  };

//--- Phase 2.5 SuperTrend ablation arm (research switch; 0 = v1.11 baseline)
enum ENUM_ABLATION_MODE
  {
   ABLATION_BASELINE              = 0,  // A: ST flip + EMA filter + ST reversal exit (v1.11 default)
   ABLATION_ST_NO_ST_EXIT         = 1,  // B: ST flip + EMA filter, no ST exit
   ABLATION_EMA_CROSS_ONLY        = 2,  // C: EMA20/50 cross only, no ST in decisions
   ABLATION_EMA_CROSS_ST_FILTER   = 3,  // D: EMA20/50 cross + SuperTrend direction filter
   ABLATION_ST_NO_EMA_NO_ST_EXIT  = 4,  // E: ST flip, no EMA filter, no ST exit
   ABLATION_ST_NO_EMA_ST_EXIT     = 5   // F: ST flip, no EMA filter, ST exit on
  };

//--- Stop-loss mode
enum ENUM_SL_MODE
  {
   SL_MODE_ATR_MULTIPLIER = 0,  // ATR multiple
   SL_MODE_FIXED_POINTS   = 1   // Fixed points
  };

//--- Take-profit mode
enum ENUM_TP_MODE
  {
   TP_MODE_RR_RATIO       = 0,  // Risk:Reward ratio based on SL distance
   TP_MODE_ATR_MULTIPLIER = 1,  // ATR multiple
   TP_MODE_FIXED_POINTS   = 2   // Fixed points
  };

//--- Lot sizing mode
enum ENUM_RISK_MODE
  {
   RISK_MODE_FIXED_LOT      = 0,  // Fixed lot
   RISK_MODE_PERCENT_EQUITY = 1   // Percent of account equity
  };

//--- SuperTrend latest-bar result
struct STResult
  {
   bool     valid;       // true when at least ATR period + 1 bars were computed
   int      dir;         // last closed bar direction: +1 bull, -1 bear, 0 warm-up
   int      prevDir;     // previous closed bar direction
   double   line;        // SuperTrend line on last closed bar
   double   atr;         // ATR value on last closed bar
   bool     flipUp;      // last closed bar flipped bearish -> bullish
   bool     flipDown;    // last closed bar flipped bullish -> bearish
  };

//--- EMA trend state (closed bars)
struct EmaTrendState
  {
   bool     valid;
   bool     bullish;
   bool     bearish;
   double   fastNow;
   double   fastPrev;
   double   slowNow;
   double   slowPrev;
  };

//--- SMC filter configuration
struct SmcConfig
  {
   ENUM_SMC_MODE mode;
   int      swingLookback;     // pivot strength for major structure and bias
   int      internalLookback;  // pivot strength for internal break trigger
   int      rangeLookback;     // bars used for premium/discount dealing range
   int      zoneLookback;      // bars searched for OB/FVG candidates
   int      retestBars;        // recent bars checked for zone retest
   int      triggerBars;       // internal break must be this recent
   double   displacementAtr;   // minimum displacement (x ATR) for an order block
  };

//--- SMC filter result
struct SmcState
  {
   bool     valid;
   int      bias;                 // major structure bias: +1 bull, -1 bear, 0 none
   double   rangeHigh;
   double   rangeLow;
   double   equilibrium;
   bool     discount;
   bool     premium;
   bool     bullZoneRetest;
   bool     bearZoneRetest;
   bool     bullInternalTrigger;
   bool     bearInternalTrigger;
   bool     longAllowed;
   bool     shortAllowed;
  };

//--- Stop/target configuration
struct ProtectionSpec
  {
   ENUM_SL_MODE slMode;
   double   slAtrMultiplier;
   int      slFixedPoints;
   ENUM_TP_MODE tpMode;
   double   tpRiskReward;
   double   tpAtrMultiplier;
   int      tpFixedPoints;
  };

//--- Sizing configuration
struct SizingSpec
  {
   ENUM_RISK_MODE riskMode;
   double   riskPercent;
   double   fixedLots;
   double   maxTotalLots;   // <= 0 means no explicit volume cap
   int      maxPositions;   // per-symbol position cap (hedging accounts)
   double   maxMarginUsagePct; // <= 0 disables the EA-owned margin cap
   double   ownMarginUsed;  // current margin of EA-owned positions (account currency)
   bool     allowMinLotOverRisk; // probe mode only: round up to broker min lot when risk budget is smaller
  };

#endif // SMCTREND_TYPES_MQH
