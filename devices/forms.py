from django import forms

from .models import DeviceRegistration


class DeviceForm(forms.ModelForm):
    device_type = forms.ChoiceField(choices=DeviceRegistration._meta.get_field("device_type").choices, initial="laptop", required=False)

    def clean_device_type(self):
        return self.cleaned_data["device_type"] or "laptop"

    class Meta:
        model = DeviceRegistration
        fields = ("label", "device_type", "platform")
        labels = {"label": "Device name", "platform": "Operating system"}
