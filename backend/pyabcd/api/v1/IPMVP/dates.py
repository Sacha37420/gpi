from datetime import datetime

class Date:
    def __init__(self, value, fmt='%Y-%m-%d'):
        self.format = fmt
        self.date_str = None
        self.date_dt = None
        if isinstance(value, datetime):
            self.date_dt = value
        elif isinstance(value, str):
            self.date_str = value
        else:
            raise ValueError('Date must be str or datetime')

    def setformat(self, fmt):
        self.format = fmt

    def as_datetime(self):
        if self.date_dt is not None:
            return self.date_dt
        elif self.date_str is not None:
            try:
                return datetime.strptime(self.date_str, self.format)
            except Exception as e:
                raise ValueError(f"Impossible de parser '{self.date_str}' avec le format '{self.format}': {e}")
        else:
            return None

    def as_str(self):
        if self.date_str is not None:
            return self.date_str
        elif self.date_dt is not None:
            return self.date_dt.strftime(self.format)
        else:
            return None
    def get_month_between(self, other_date:'Date')->list:
        start_date = self.as_datetime()
        end_date = other_date.as_datetime()
        if start_date is None or end_date is None:
            raise ValueError("Both dates must be valid datetime objects")
        if start_date > end_date:
            start_date, end_date = end_date, start_date
        months = []
        current_date = start_date.replace(day=1)
        while current_date <= end_date:
            months.append({"year": current_date.year, "month": current_date.month})
            if current_date.month == 12:
                current_date = current_date.replace(year=current_date.year + 1, month=1)
            else:
                current_date = current_date.replace(month=current_date.month + 1)
        return months
    def __repr__(self):
        return f"Date(str={self.date_str}, dt={self.date_dt}, format='{self.format}')"
