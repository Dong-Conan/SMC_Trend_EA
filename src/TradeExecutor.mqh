//+------------------------------------------------------------------+
//|                                              TradeExecutor.mqh   |
//|                  SMC Trend EA - order execution wrapper          |
//+------------------------------------------------------------------+
#ifndef SMCTREND_TRADEEXECUTOR_MQH
#define SMCTREND_TRADEEXECUTOR_MQH

#include "Types.mqh"
#include <Trade\Trade.mqh>

// 封装 CTrade 的执行层：
//  - Init 设置 magic / deviation / 非异步 / 品种 filling 类型；
//  - 所有查询和按 ticket 平仓都会再次校验 symbol + magic (+ type)；
//  - 不声明任何 input，不依赖 Journal / RiskManager。
class CTradeExecutor
  {
private:
   CTrade            m_trade;
   string            m_symbol;
   long              m_magic;
   int               m_slippagePoints;
   int               m_maxRetries;
   bool              m_initialized;

   // 将价格对齐到 symbol 的最小跳动并规范化到 digits 位小数。
   double            AlignToTick(const double price, const double tickSize, const int digits) const
     {
      double steps = MathRound(price / tickSize);
      return NormalizeDouble(steps * tickSize, digits);
     }

   // 开仓：只重试服务器已明确拒绝、请求确定未成交的 retcode
   // （见 docs/EXEC_IMPLEMENTATION.md §1.4）。
   static bool       IsRetryableOpenRetcode(const uint rc)
     {
      switch(rc)
        {
         case TRADE_RETCODE_REQUOTE:            // 10004 报价已变 (instant execution)
         case TRADE_RETCODE_PRICE_CHANGED:      // 10020 价格已变 (market execution)
         case TRADE_RETCODE_PRICE_OFF:          // 10021 无可用报价
         case TRADE_RETCODE_TOO_MANY_REQUESTS:  // 10024 请求过于频繁
            return true;
         default:
            return false;
        }
     }

   // 平仓：按 ticket 的平仓是幂等的（重试前会先检查 ticket 是否已不存在），
   // 因而额外允许结果不确定的网络类 retcode（TIMEOUT / CONNECTION）。
   static bool       IsRetryableCloseRetcode(const uint rc)
     {
      if(IsRetryableOpenRetcode(rc))
         return true;
      switch(rc)
        {
         case TRADE_RETCODE_TIMEOUT:            // 10012 请求超时
         case TRADE_RETCODE_CONNECTION:         // 10031 无法连接交易服务器
            return true;
         default:
            return false;
        }
     }

   // 策略测试器/优化模式下不做 Sleep。
   static bool       IsTesterMode(void)
     {
      return (MQLInfoInteger(MQL_TESTER) != 0 || MQLInfoInteger(MQL_OPTIMIZATION) != 0);
     }

   // 按 ticket 重新选中持仓；0 表示已不存在。
   static bool       PositionTicketExists(const ulong ticket)
     {
      return PositionSelectByTicket(ticket);
     }

public:
                     CTradeExecutor();
   bool              Init(const string symbol, long magic, int slippagePoints, int maxRetries);
   int               CountPositions(const string symbol, long magic, int typeFilter) const;
   bool              HasPosition(const string symbol, long magic, int typeFilter) const;
   double            SumVolumeAll(long magic, int typeFilter) const;
   double            SumMarginAll(long magic, string &error) const;
   int               ClosePositions(const string symbol, long magic, int typeFilter, string &error);
   bool              OpenMarket(const string symbol, int direction, double lots, double slDistance, double tpDistance, string &error, ulong &ticket);
  };

//+------------------------------------------------------------------+
CTradeExecutor::CTradeExecutor()
  {
   m_symbol = "";
   m_magic = 0;
   m_slippagePoints = 0;
   m_maxRetries = 0;
   m_initialized = false;
  }

//+------------------------------------------------------------------+
//| 初始化执行器。成功后 m_trade 的 magic/deviation/async/filling 生效。 |
//+------------------------------------------------------------------+
bool CTradeExecutor::Init(const string symbol, long magic, int slippagePoints, int maxRetries)
  {
   m_initialized = false;
   m_symbol = "";
   if(symbol == "")
     {
      PrintFormat("[ERROR] TradeExecutor::Init: empty symbol");
      return false;
     }
   long digits = 0;
   if(!SymbolInfoInteger(symbol, SYMBOL_DIGITS, digits))
     {
      PrintFormat("[ERROR] TradeExecutor::Init: unknown symbol %s (err=%d)", symbol, GetLastError());
      return false;
     }
   if(slippagePoints < 0)
      slippagePoints = 0;
   if(maxRetries < 0)
      maxRetries = 0;

   m_trade.SetExpertMagicNumber((ulong)magic);
   m_trade.SetDeviationInPoints((ulong)slippagePoints);
   m_trade.SetAsyncMode(false);
   if(!m_trade.SetTypeFillingBySymbol(symbol))
     {
      // SetTypeFillingBySymbol 仅识别 FOK / IOC 标志；交易所执行模式下品种可能只支持
      // ORDER_FILLING_RETURN（无 FOK/IOC 标志），此时显式回退到 RETURN。
      // 其它执行模式由 CTrade::FillingCheck 在发送前按品种自动匹配。
      ENUM_SYMBOL_TRADE_EXECUTION execMode = (ENUM_SYMBOL_TRADE_EXECUTION)SymbolInfoInteger(symbol, SYMBOL_TRADE_EXEMODE);
      if(execMode == SYMBOL_TRADE_EXECUTION_EXCHANGE)
         m_trade.SetTypeFilling(ORDER_FILLING_RETURN);
     }

   m_symbol = symbol;
   m_magic = magic;
   m_slippagePoints = slippagePoints;
   m_maxRetries = maxRetries;
   m_initialized = true;
   return true;
  }

//+------------------------------------------------------------------+
//| 统计 symbol + magic (+ typeFilter) 的持仓数量。typeFilter=-1 表示全部。 |
//+------------------------------------------------------------------+
int CTradeExecutor::CountPositions(const string symbol, long magic, int typeFilter) const
  {
   int count = 0;
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(PositionGetString(POSITION_SYMBOL) != symbol)
         continue;
      if(PositionGetInteger(POSITION_MAGIC) != magic)
         continue;
      if(typeFilter != -1 && PositionGetInteger(POSITION_TYPE) != (long)typeFilter)
         continue;
      count++;
     }
   return count;
  }

//+------------------------------------------------------------------+
bool CTradeExecutor::HasPosition(const string symbol, long magic, int typeFilter) const
  {
   return (CountPositions(symbol, magic, typeFilter) > 0);
  }

//+------------------------------------------------------------------+
//| 汇总所有品种上 magic (+ typeFilter) 的持仓手数。             |
//+------------------------------------------------------------------+
double CTradeExecutor::SumVolumeAll(long magic, int typeFilter) const
  {
   double totalVolume = 0.0;
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(PositionGetInteger(POSITION_MAGIC) != magic)
         continue;
      if(typeFilter != -1 && PositionGetInteger(POSITION_TYPE) != (long)typeFilter)
         continue;
      totalVolume += PositionGetDouble(POSITION_VOLUME);
     }
   return NormalizeDouble(totalVolume, 8);
  }

//+------------------------------------------------------------------+
//| Sum margin currently used by all positions owned by magic.       |
//| Returns -1.0 and sets error if any OrderCalcMargin call fails.   |
//+------------------------------------------------------------------+
double CTradeExecutor::SumMarginAll(long magic, string &error) const
  {
   error = "";
   double totalMargin = 0.0;
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(PositionGetInteger(POSITION_MAGIC) != magic)
         continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      long type = PositionGetInteger(POSITION_TYPE);
      double volume = PositionGetDouble(POSITION_VOLUME);
      double price = PositionGetDouble(POSITION_PRICE_CURRENT);
      if(!MathIsValidNumber(price) || price <= 0.0)
         price = PositionGetDouble(POSITION_PRICE_OPEN);
      if(sym == "" || volume <= 0.0 || !MathIsValidNumber(volume) ||
         !MathIsValidNumber(price) || price <= 0.0)
        {
         error = StringFormat("invalid position data ticket=%s symbol=%s volume=%.2f price=%.5f",
                              IntegerToString((long)ticket), sym, volume, price);
         return -1.0;
        }
      ENUM_ORDER_TYPE orderType = (type == POSITION_TYPE_BUY) ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
      double margin = 0.0;
      if(!OrderCalcMargin(orderType, sym, volume, price, margin) ||
         !MathIsValidNumber(margin) || margin < 0.0)
        {
         error = StringFormat("OrderCalcMargin failed for margin summary ticket=%s symbol=%s",
                              IntegerToString((long)ticket), sym);
         return -1.0;
        }
      totalMargin += margin;
     }
   if(!MathIsValidNumber(totalMargin) || totalMargin < 0.0)
     {
      error = "invalid total own margin";
      return -1.0;
     }
   return totalMargin;
  }

//+------------------------------------------------------------------+
//| 平掉 symbol + magic (+ typeFilter) 的全部持仓。               |
//|  - 先快照 ticket，再逐个按 ticket 调用 PositionClose；          |
//|  - 每次调用前后都校验 POSITION_MAGIC，绝不平其它 magic 的持仓； |
//|  - 只对可重试 retcode 重试，最多 m_maxRetries 次；             |
//|  - 返回实际平掉的持仓数；error 仅在 remaining==0 时为空。       |
//+------------------------------------------------------------------+
int CTradeExecutor::ClosePositions(const string symbol, long magic, int typeFilter, string &error)
  {
   error = "";
   if(!m_initialized)
     {
      error = "ClosePositions: TradeExecutor not initialized";
      return 0;
     }
   if(magic != m_magic)
     {
      error = "ClosePositions: refused, magic " + IntegerToString(magic) +
              " does not match executor magic " + IntegerToString(m_magic);
      return 0;
     }
   if(symbol == "")
     {
      error = "ClosePositions: empty symbol";
      return 0;
     }

   // 1) 先收集匹配 ticket，避免边遍历边平仓导致索引错位。
   ulong tickets[];
   int count = 0;
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(PositionGetString(POSITION_SYMBOL) != symbol)
         continue;
      if(PositionGetInteger(POSITION_MAGIC) != magic)
         continue;
      if(typeFilter != -1 && PositionGetInteger(POSITION_TYPE) != (long)typeFilter)
         continue;
      ArrayResize(tickets, count + 1, 32);
      tickets[count] = ticket;
      count++;
     }

   int closedCount = 0;
   string lastFailure = "";
   int attempts = m_maxRetries + 1;
   for(int k = 0; k < count; k++)
     {
      ulong ticket = tickets[k];
      // 调用前再次确认 ticket 仍存在且仍匹配过滤条件（防御性校验）。
      if(!PositionTicketExists(ticket))
         continue; // 快照后已被外部平掉，不计入本函数平仓数
      if(PositionGetString(POSITION_SYMBOL) != symbol ||
         PositionGetInteger(POSITION_MAGIC) != magic ||
         (typeFilter != -1 && PositionGetInteger(POSITION_TYPE) != (long)typeFilter))
         continue;

      bool closed = false;
      string ticketFailure = "";
      for(int attempt = 0; attempt < attempts; attempt++)
        {
         if(attempt > 0)
           {
            if(!PositionTicketExists(ticket))
              {
               closed = true; // 上一次请求已生效
               break;
              }
            if(!IsTesterMode())
               Sleep(100);
           }

         bool sent = m_trade.PositionClose(ticket, (ulong)m_slippagePoints);
         uint rc = m_trade.ResultRetcode();
         string desc = m_trade.ResultRetcodeDescription();
         string cmt = m_trade.ResultComment();
         bool stillOpen = PositionTicketExists(ticket);

         if(!stillOpen)
           {
            // retcode 即使不是 DONE（例如 TIMEOUT 后成交），只要 ticket 已不存在即视为已平。
            closed = true;
            ticketFailure = "";
            break;
           }

         ticketFailure = StringFormat("ticket=%s attempt=%d/%d sent=%s retcode=%s (%s) comment=%s",
                                      IntegerToString((long)ticket), attempt + 1, attempts,
                                      (sent ? "true" : "false"), IntegerToString((long)rc), desc, cmt);

         // retcode= DONE/DONE_PARTIAL 但 ticket 仍在（部分平仓/尚未完全平）：不再重试，
         // 交回上层在后续 bar 重试；剩余数量会在函数末尾重新统计。
         if(rc == TRADE_RETCODE_DONE || rc == TRADE_RETCODE_DONE_PARTIAL)
            break;
         if(!IsRetryableCloseRetcode(rc))
            break;
        }

      if(closed)
        {
         closedCount++;
        }
      else
        {
         lastFailure = ticketFailure;
         PrintFormat("[ERROR] TradeExecutor::ClosePositions: %s", lastFailure);
        }
     }

   int remaining = CountPositions(symbol, magic, typeFilter);
   if(remaining == 0)
     {
      error = "";
     }
   else
     {
      error = "ClosePositions " + symbol + " magic=" + IntegerToString(magic) + ": " +
              IntegerToString(remaining) + " matching position(s) remain";
      if(lastFailure != "")
         error += "; last failure: " + lastFailure;
     }
   return closedCount;
  }

//+------------------------------------------------------------------+
//| 市价开仓（同时附带服务端 SL/TP）。                            |
//|  - 每次尝试都重新读取 tick，按最新 Ask/Bid 重算 SL/TP 并对齐跳动； |
//|  - 成功条件严格为 retcode∈{DONE,DONE_PARTIAL} 且 ResultDeal()>0； |
//|  - 失败时 error 含 retcode / 描述 / broker comment；            |
//|  - 仅对可重试 retcode 重试，总尝试次数 = 1 + m_maxRetries。     |
//+------------------------------------------------------------------+
bool CTradeExecutor::OpenMarket(const string symbol, int direction, double lots, double slDistance, double tpDistance, string &error, ulong &ticket)
  {
   error = "";
   ticket = 0;
   if(!m_initialized)
     {
      error = "OpenMarket: TradeExecutor not initialized";
      return false;
     }
   if(symbol == "")
     {
      error = "OpenMarket: empty symbol";
      return false;
     }
   if(direction != SMCTREND_DIR_BUY && direction != SMCTREND_DIR_SELL)
     {
      error = "OpenMarket: invalid direction " + IntegerToString(direction);
      return false;
     }
   if(!MathIsValidNumber(lots) || lots <= 0.0)
     {
      error = "OpenMarket: invalid lots " + DoubleToString(lots, 2);
      return false;
     }
   if(!MathIsValidNumber(slDistance) || slDistance <= 0.0)
     {
      error = "OpenMarket: invalid slDistance " + DoubleToString(slDistance, 8) + " (must be > 0)";
      return false;
     }
   if(!MathIsValidNumber(tpDistance) || tpDistance <= 0.0)
     {
      error = "OpenMarket: invalid tpDistance " + DoubleToString(tpDistance, 8) + " (must be > 0)";
      return false;
     }

   long digitsLong = 0;
   if(!SymbolInfoInteger(symbol, SYMBOL_DIGITS, digitsLong))
     {
      error = "OpenMarket: symbol info unavailable for " + symbol;
      return false;
     }
   int digits = (int)digitsLong;
   if(digits < 0 || digits > 8)
     {
      error = "OpenMarket: unsupported digits " + IntegerToString(digits) + " for " + symbol;
      return false;
     }
   double tickSize = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tickSize) || tickSize <= 0.0)
      tickSize = SymbolInfoDouble(symbol, SYMBOL_POINT);
   if(!MathIsValidNumber(tickSize) || tickSize <= 0.0)
     {
      error = "OpenMarket: invalid tick size for " + symbol;
      return false;
     }

   string side = (direction == SMCTREND_DIR_BUY) ? "BUY" : "SELL";
   int attempts = m_maxRetries + 1;
   for(int attempt = 0; attempt < attempts; attempt++)
     {
      if(attempt > 0 && !IsTesterMode())
         Sleep(100);

      MqlTick tick;
      ZeroMemory(tick);
      if(!SymbolInfoTick(symbol, tick) ||
         !MathIsValidNumber(tick.ask) || !MathIsValidNumber(tick.bid) ||
         tick.ask <= 0.0 || tick.bid <= 0.0)
        {
         error = StringFormat("OpenMarket %s %s attempt %d/%d: invalid market tick (bid=%s ask=%s)",
                              symbol, side, attempt + 1, attempts,
                              DoubleToString(tick.bid, digits), DoubleToString(tick.ask, digits));
         return false;
        }

      double entry = (direction == SMCTREND_DIR_BUY) ? tick.ask : tick.bid;
      double slRaw;
      double tpRaw;
      if(direction == SMCTREND_DIR_BUY)
        {
         slRaw = entry - slDistance;
         tpRaw = entry + tpDistance;
        }
      else
        {
         slRaw = entry + slDistance;
         tpRaw = entry - tpDistance;
        }
      double sl = AlignToTick(slRaw, tickSize, digits);
      double tp = AlignToTick(tpRaw, tickSize, digits);

      bool validLevels;
      if(direction == SMCTREND_DIR_BUY)
         validLevels = (MathIsValidNumber(sl) && MathIsValidNumber(tp) && sl > 0.0 && sl < entry && tp > entry);
      else
         validLevels = (MathIsValidNumber(sl) && MathIsValidNumber(tp) && tp > 0.0 && tp < entry && sl > entry);
      if(!validLevels)
        {
         error = StringFormat("OpenMarket %s %s: invalid SL/TP after tick alignment (entry=%s sl=%s tp=%s tickSize=%s)",
                              symbol, side, DoubleToString(entry, digits), DoubleToString(sl, digits),
                              DoubleToString(tp, digits), DoubleToString(tickSize, digits + 1));
         return false;
        }

      bool sent;
      if(direction == SMCTREND_DIR_BUY)
         sent = m_trade.Buy(lots, symbol, 0.0, sl, tp, "SMCTrend");
      else
         sent = m_trade.Sell(lots, symbol, 0.0, sl, tp, "SMCTrend");

      uint rc = m_trade.ResultRetcode();
      ulong deal = m_trade.ResultDeal();
      ulong order = m_trade.ResultOrder();
      string desc = m_trade.ResultRetcodeDescription();
      string cmt = m_trade.ResultComment();

      if((rc == TRADE_RETCODE_DONE || rc == TRADE_RETCODE_DONE_PARTIAL) && deal > 0)
        {
         ticket = (order > 0) ? order : deal;
         error = "";
         return true;
        }

      error = StringFormat("OpenMarket %s %s lots=%s attempt %d/%d failed: sent=%s retcode=%s (%s) comment=%s deal=%s order=%s entry=%s sl=%s tp=%s",
                           symbol, side, DoubleToString(lots, 2), attempt + 1, attempts,
                           (sent ? "true" : "false"), IntegerToString((long)rc), desc, cmt,
                           IntegerToString((long)deal), IntegerToString((long)order),
                           DoubleToString(entry, digits), DoubleToString(sl, digits), DoubleToString(tp, digits));
      if(!IsRetryableOpenRetcode(rc))
         break;
     }
   return false;
  }

#endif // SMCTREND_TRADEEXECUTOR_MQH
