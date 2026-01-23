from django import forms


class BookingRequestForm(forms.Form):
    LEVEL_CHOICES = [
        ("", "Select level"),
        ("gcse", "GCSE"),
        ("a-level", "A-Level"),
    ]

    EXAM_BOARD_CHOICES = [
        ("aqa", "AQA"),
        ("pearson-edexcel", "Pearson Edexcel"),
        ("ocr", "OCR"),
        ("wjec", "WJEC"),
        ("eduqas", "Eduqas"),
        ("ccea", "CCEA"),
    ]

    DURATION_CHOICES = [
        (30, "30 minutes"),
        (60, "60 minutes"),
        (90, "90 minutes"),
        (120, "120 minutes"),
        (150, "150 minutes"),
        (180, "180 minutes"),
    ]

    name = forms.CharField(max_length=120)
    email = forms.EmailField()
    phone = forms.CharField(max_length=40, required=False)
    level = forms.ChoiceField(choices=LEVEL_CHOICES)
    exam_board = forms.ChoiceField(choices=EXAM_BOARD_CHOICES, required=False)
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 4}),
    )
    date = forms.DateField(input_formats=["%Y-%m-%d"])
    start_time = forms.TimeField(input_formats=["%H:%M"])
    duration = forms.TypedChoiceField(choices=DURATION_CHOICES, coerce=int)

    def clean(self):
        cleaned_data = super().clean()
        level = cleaned_data.get("level")
        exam_board = cleaned_data.get("exam_board")
        if level == "a-level" and not exam_board:
            self.add_error("exam_board", "Please select an exam board.")
        return cleaned_data
