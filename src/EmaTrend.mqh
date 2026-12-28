//+------------------------------------------------------------------+
//| EmaTrend.mqh                                                     |
//| EMA trend reader on CLOSED bars (shift 1 and shift 2)            |
//| Reference: docs/STRATEGY_SPEC.md sections 2, 3.2, 3.3           |
//+------------------------------------------------------------------+
#ifndef SMCTREND_EMATREND_MQH
#define SMCTREND_EMATREND_MQH

#include "Types.mqh"

class CEmaTrend
  {
private:
   int      m_fastHandle;
   int      m_slowHandle;
   bool     m_initialized;

   static void ClearState(EmaTrendState &state)
     {
      state.valid = false;
      state.bullish = false;
      state.bearish = false;
      state.fastNow = 0.0;
      state.fastPrev = 0.0;
      state.slowNow = 0.0;
      state.slowPrev = 0.0;
     }

   // EMA of positive prices must be finite, strictly positive and not an empty sentinel.
   static bool IsValidValue(const double value)
     {
      if(!MathIsValidNumber(value))
         return false;
      if(value <= 0.0)
         return false;
      if(value == EMPTY_VALUE || value >= 1.0e300)
         return false;
      return true;
     }

public:
   CEmaTrend()
     {
      m_fastHandle = INVALID_HANDLE;
      m_slowHandle = INVALID_HANDLE;
      m_initialized = false;
     }

   ~CEmaTrend()
     {
      Deinit();
     }

   bool Init(const string symbol, ENUM_TIMEFRAMES tf, int fastPeriod, int slowPeriod)
     {
      // Re-initialisation is safe: release any previous handles first.
      Deinit();

      if(StringLen(symbol) == 0)
         return false;
      if(fastPeriod < 1 || slowPeriod < 1)
         return false;

      const int fastHandle = iMA(symbol, tf, fastPeriod, 0, MODE_EMA, PRICE_CLOSE);
      if(fastHandle == INVALID_HANDLE)
         return false;
      const int slowHandle = iMA(symbol, tf, slowPeriod, 0, MODE_EMA, PRICE_CLOSE);
      if(slowHandle == INVALID_HANDLE)
        {
         // Do not leak the fast handle when the slow handle cannot be created.
         IndicatorRelease(fastHandle);
         return false;
        }

      m_fastHandle = fastHandle;
      m_slowHandle = slowHandle;
      m_initialized = true;
      return true;
     }

   // Idempotent: safe to call from the destructor, OnDeinit and before re-Init.
   void Deinit()
     {
      if(m_fastHandle != INVALID_HANDLE)
        {
         IndicatorRelease(m_fastHandle);
         m_fastHandle = INVALID_HANDLE;
        }
      if(m_slowHandle != INVALID_HANDLE)
        {
         IndicatorRelease(m_slowHandle);
         m_slowHandle = INVALID_HANDLE;
        }
      m_initialized = false;
     }

   // Never blocks: returns false (state.valid=false) while indicator data is not ready.
   // requireBothSlopes=true also requires fastNow>fastPrev && slowNow>slowPrev (bull)
   // or fastNow<fastPrev && slowNow<slowPrev (bear). Flat values are a transition state.
   bool Read(EmaTrendState &state, bool requireBothSlopes) const
     {
      ClearState(state);
      if(!m_initialized || m_fastHandle == INVALID_HANDLE || m_slowHandle == INVALID_HANDLE)
         return false;

      // Dynamic arrays are required: ArraySetAsSeries() rejects static arrays.
      // With AS_SERIES=true, logical index 0 is the NEWEST element of the copied slice.
      double fastBuf[];
      double slowBuf[];
      if(!ArraySetAsSeries(fastBuf, true) || !ArraySetAsSeries(slowBuf, true))
         return false;

      // start_pos=1 -> most recent CLOSED bar (shift 1); count=2 -> shifts 1 and 2.
      // Series ordering: buf[0] = shift 1 (now), buf[1] = shift 2 (previous).
      const int fastCopied = CopyBuffer(m_fastHandle, 0, 1, 2, fastBuf);
      if(fastCopied != 2)
         return false;
      const int slowCopied = CopyBuffer(m_slowHandle, 0, 1, 2, slowBuf);
      if(slowCopied != 2)
         return false;
      if(ArraySize(fastBuf) < 2 || ArraySize(slowBuf) < 2)
         return false;

      const double fastNow = fastBuf[0];
      const double fastPrev = fastBuf[1];
      const double slowNow = slowBuf[0];
      const double slowPrev = slowBuf[1];
      if(!IsValidValue(fastNow) || !IsValidValue(fastPrev) ||
         !IsValidValue(slowNow) || !IsValidValue(slowPrev))
         return false;

      state.fastNow = fastNow;
      state.fastPrev = fastPrev;
      state.slowNow = slowNow;
      state.slowPrev = slowPrev;

      bool bullish = false;
      bool bearish = false;
      if(fastNow > slowNow)
        {
         if(!requireBothSlopes || (fastNow > fastPrev && slowNow > slowPrev))
            bullish = true;
        }
      else if(fastNow < slowNow)
        {
         if(!requireBothSlopes || (fastNow < fastPrev && slowNow < slowPrev))
            bearish = true;
        }

      state.bullish = bullish;
      state.bearish = bearish;
      state.valid = true;
      return true;
     }
  };

#endif // SMCTREND_EMATREND_MQH
