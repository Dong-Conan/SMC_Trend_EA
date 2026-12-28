//+------------------------------------------------------------------+
//| DailyLossGuard.mqh                                               |
//| Account-level daily drawdown guard persisted in GlobalVariables  |
//+------------------------------------------------------------------+
#ifndef SMCTREND_DAILYLOSSGUARD_MQH
#define SMCTREND_DAILYLOSSGUARD_MQH

class CDailyLossGuard
  {
private:
   long   m_login;
   bool   m_initialized;
   bool   m_blocked;
   int    m_dayKey;
   double m_baseline;
   string m_dayName;
   string m_eqName;

   //--- Best-effort GlobalVariable write. Failure is never fatal; the
   //--- in-memory baseline stays valid and persistence is retried later.
   static bool WriteGlobalDouble(const string name, const double value)
     {
      if(name == "")
         return(false);
      datetime result = GlobalVariableSet(name, value);
      return(result != 0);
     }

public:
   CDailyLossGuard()
     {
      m_login = 0;
      m_initialized = false;
      m_blocked = false;
      m_dayKey = 0;
      m_baseline = 0.0;
      m_dayName = "";
      m_eqName = "";
     }

   //--- accountLogin must be a valid positive MT5 account login.
   //--- Returns false and leaves the guard uninitialized for invalid input.
   bool Init(long accountLogin)
     {
      m_login = 0;
      m_initialized = false;
      m_blocked = false;
      m_dayKey = 0;
      m_baseline = 0.0;
      m_dayName = "";
      m_eqName = "";
      if(accountLogin <= 0)
         return(false);

      m_login = accountLogin;
      string loginText = IntegerToString(accountLogin);
      m_dayName = "SMCT_" + loginText + "_DAY";
      m_eqName = "SMCT_" + loginText + "_DAYEQ";
      m_initialized = true;
      return(true);
     }

   //--- Call every tick (and whenever account equity changes).
   //--- Returns the current blocked state; justBreached is true only on the
   //--- false -> true transition. blocked is forced false when disabled or
   //--- when limitPercent <= 0 / not finite, so a later re-enable can breach
   //--- again. Invalid inputs leave the previous state untouched.
   bool Update(double equity, datetime serverTime, double limitPercent, bool enabled, bool &justBreached)
     {
      justBreached = false;
      if(!m_initialized)
         return(m_blocked);
      if(!MathIsValidNumber(equity) || equity <= 0.0)
         return(m_blocked);
      if(serverTime <= 0)
         return(m_blocked);

      MqlDateTime dt;
      ZeroMemory(dt);
      if(!TimeToStruct(serverTime, dt))
         return(m_blocked);
      if(dt.year < 1970 || dt.mon < 1 || dt.mon > 12 || dt.day < 1 || dt.day > 31)
         return(m_blocked);
      int todayKey = dt.year * 10000 + dt.mon * 100 + dt.day;

      //--- Shared baseline stored by any chart of this account
      bool storedDayOk = false;
      bool storedEqOk = false;
      double storedEq = 0.0;
      if(GlobalVariableCheck(m_dayName))
        {
         double storedDay = GlobalVariableGet(m_dayName);
         if(MathIsValidNumber(storedDay) && storedDay == (double)todayKey)
            storedDayOk = true;
        }
      if(GlobalVariableCheck(m_eqName))
        {
         storedEq = GlobalVariableGet(m_eqName);
         if(MathIsValidNumber(storedEq) && storedEq > 0.0)
            storedEqOk = true;
        }

      bool memoryToday = (m_dayKey == todayKey && MathIsValidNumber(m_baseline) && m_baseline > 0.0);
      if(storedDayOk && storedEqOk)
        {
         //--- Same-day restart or another chart already rolled the day:
         //--- reuse the persisted account baseline.
         m_baseline = storedEq;
         m_dayKey = todayKey;
        }
      else
        {
         //--- New day / missing record, or retry persistence of an
         //--- in-memory baseline whose previous GV write failed.
         if(!memoryToday)
           {
            m_baseline = equity;
            m_dayKey = todayKey;
           }
         //--- Write EQ before DAY so a crash between the two writes can
         //--- never expose today's day key with a stale equity baseline.
         bool eqReady = (storedEqOk && storedEq == m_baseline);
         if(!eqReady)
            eqReady = WriteGlobalDouble(m_eqName, m_baseline);
         if(eqReady && !storedDayOk)
           {
            //--- A failed DAY write is non-fatal: this instance keeps using
            //--- its in-memory baseline and retries on the next Update().
            WriteGlobalDouble(m_dayName, (double)m_dayKey);
           }
        }

      double drawdownPct = 0.0;
      if(m_baseline > 0.0)
         drawdownPct = (m_baseline - equity) / m_baseline * 100.0;

      bool limitValid = (MathIsValidNumber(limitPercent) && limitPercent > 0.0);
      bool nowBlocked = (enabled && limitValid && MathIsValidNumber(drawdownPct) && drawdownPct >= limitPercent);
      justBreached = (nowBlocked && !m_blocked);
      m_blocked = nowBlocked;
      return(m_blocked);
     }

   bool IsBlocked() const
     {
      return(m_blocked);
     }

   double BaselineEquity() const
     {
      return(m_baseline);
     }

   //--- (baseline - equity) / baseline * 100. Negative means equity is above
   //--- the baseline. Returns 0.0 when no valid baseline/equity is available.
   double CurrentDrawdownPct(double equity) const
     {
      if(!MathIsValidNumber(equity) || !MathIsValidNumber(m_baseline) || m_baseline <= 0.0)
         return(0.0);
      double pct = (m_baseline - equity) / m_baseline * 100.0;
      if(!MathIsValidNumber(pct))
         return(0.0);
      return(pct);
     }
  };

#endif // SMCTREND_DAILYLOSSGUARD_MQH
//+------------------------------------------------------------------+
